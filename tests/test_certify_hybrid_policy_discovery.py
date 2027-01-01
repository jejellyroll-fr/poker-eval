import copy
import csv
import hashlib
import json
import multiprocessing
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

import certify_hybrid_policy_discovery as cert_module
from certify_hybrid_policy_discovery import (
    _atomic_text_writer,
    _atomic_write,
    _canonical_digest,
    _certification_lock,
    _certifier_argv,
    _expected_certificate_pairs,
    _load_profile_jobs,
    _read,
    _source_matrix_digest,
    certify,
    regenerate_delta_reports,
)
from solver_profiles import SolverProfileError


def _matrix_and_profile_dir():
    artifact_dir = ROOT / "research/strategy_generalization/results/hybrid-policy-discovery-v1"
    matrix = json.loads((artifact_dir / "hybrid-policy-ev-matrix-v1.json").read_text())
    return matrix, artifact_dir / "combined-profiles"


def _hold_native_staging_lock(root, started, entered, release):
    started.set()
    with _certification_lock(Path(root)):
        entered.set()
        if not release.wait(15):
            raise TimeoutError("test failed to release lock")


def test_native_staging_lock_serializes_processes_and_releases_on_error(tmp_path):
    ctx = multiprocessing.get_context("spawn")
    started1, entered1, release1 = (ctx.Event() for _ in range(3))
    started2, entered2, release2 = (ctx.Event() for _ in range(3))
    first = ctx.Process(target=_hold_native_staging_lock,
                        args=(str(tmp_path), started1, entered1, release1))
    second = ctx.Process(target=_hold_native_staging_lock,
                         args=(str(tmp_path), started2, entered2, release2))
    first.start()
    try:
        assert entered1.wait(10)
        second.start()
        assert started2.wait(10)
        assert not entered2.wait(0.3)
        release1.set()
        assert entered2.wait(10)
    finally:
        release1.set()
        release2.set()
        first.join(10)
        if second.pid is not None:
            second.join(10)
        for process in (first, second):
            if process.is_alive():
                process.terminate()
                process.join(5)
    assert first.exitcode == second.exitcode == 0

    with pytest.raises(ValueError), _certification_lock(tmp_path):
        raise ValueError("native failure")
    assert not (tmp_path / "build/.hybrid-certification.lock").exists()


def test_native_staging_lock_does_not_remove_existing_lock(tmp_path, monkeypatch):
    import certify_hybrid_policy_discovery as module

    lock = tmp_path / "build/.hybrid-certification.lock"
    lock.mkdir(parents=True)
    monkeypatch.setattr(module, "_CERTIFICATION_LOCK_TIMEOUT", 0.0)
    with pytest.raises(SolverProfileError, match="lock timed out"), _certification_lock(tmp_path):
        pytest.fail("an existing lock must not be acquired")
    assert lock.is_dir()


def test_report_only_respects_native_certification_lock(tmp_path, monkeypatch):
    import certify_hybrid_policy_discovery as module

    lock = tmp_path / "build/.hybrid-certification.lock"
    lock.mkdir(parents=True)
    monkeypatch.setattr(module, "_CERTIFICATION_LOCK_TIMEOUT", 0.0)
    with pytest.raises(SolverProfileError, match="lock timed out"):
        regenerate_delta_reports(tmp_path, root=tmp_path)
    assert lock.is_dir()


def test_atomic_output_keeps_previous_bytes_on_failure(tmp_path):
    destination = tmp_path / "certificate.json"
    destination.write_bytes(b"previous")
    with (
        patch("certify_hybrid_policy_discovery.os.replace", side_effect=OSError("failed")),
        pytest.raises(OSError, match="failed"),
    ):
        _atomic_write(destination, b"new")
    assert destination.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [destination]

    with pytest.raises(ValueError), _atomic_text_writer(destination) as handle:
        handle.write("incomplete")
        raise ValueError("failed")
    assert destination.read_bytes() == b"previous"


def test_report_set_restores_previous_files_after_publication_failure(tmp_path, monkeypatch):
    first, added, last = (tmp_path / name for name in ("first", "added", "last"))
    first.write_bytes(b"old first")
    last.write_bytes(b"old last")
    replace = cert_module.os.replace

    def fail_last(source, destination):
        if destination == last:
            raise OSError("synthetic publication failure")
        return replace(source, destination)

    monkeypatch.setattr(cert_module.os, "replace", fail_last)
    with pytest.raises(OSError, match="publication failure"):
        cert_module._publish_files(tmp_path, [(first, b"new"), (added, b"new"), (last, b"new")])
    assert first.read_bytes() == b"old first"
    assert last.read_bytes() == b"old last"
    assert not added.exists()
    assert set(tmp_path.iterdir()) == {first, last}


def test_certification_rejects_staging_directory_outside_build(tmp_path):
    root = tmp_path / "checkout"
    root.mkdir()
    artifact_dir, executable, _ = _scratch_certification_root(root)
    outside = tmp_path / "outside"
    outside.mkdir()
    staging = root / "build/hybrid-certification-inputs-v1"
    staging.symlink_to(outside, target_is_directory=True)
    with pytest.raises(SolverProfileError) as error:
        certify(root, artifact_dir, executable, workers=1)
    assert not list(outside.iterdir())
    assert "staging directory escapes" in str(error.value)


@pytest.mark.parametrize("redirect", ["staging", "certificates"])
def test_certification_rejects_redirects_within_allowed_directories(tmp_path, redirect):
    root = tmp_path / "checkout"
    root.mkdir()
    artifact_dir, executable, _ = _scratch_certification_root(root)
    if redirect == "staging":
        parent = root / "build"
        link = parent / "hybrid-certification-inputs-v1"
    else:
        parent = artifact_dir
        link = parent / "native-certificates"
    parent.mkdir(exist_ok=True)
    destination = parent / "other-directory"
    destination.mkdir()
    try:
        link.symlink_to(destination, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"symlink creation unavailable: {error}")
    with pytest.raises(SolverProfileError, match="redirected"):
        certify(root, artifact_dir, executable, workers=1)
    assert not list(destination.iterdir())


def test_source_matrix_digest_excludes_derived_certifier_outputs():
    matrix, _ = _matrix_and_profile_dir()
    before = _source_matrix_digest(matrix)
    matrix["native_certificates"] = {"source_matrix_sha256": "previous"}
    matrix["delta_vs_argmax_chips"] = {"derived": {"m": 999.0}}
    matrix["report_correction"] = {"derived": True}
    assert _source_matrix_digest(matrix) == before


def test_read_rejects_duplicate_candidate_keys(tmp_path):
    path = tmp_path / "matrix.json"
    path.write_text('{"intervention_count": {"A": 1, "A": 2}}', encoding="utf-8")
    with pytest.raises(SolverProfileError, match="duplicate JSON key"):
        _read(path)


def test_native_certifier_argv_is_independent_of_checkout_path(tmp_path):
    arguments = []
    for dirname in ("checkout-one", "different-checkout-path"):
        root = tmp_path / dirname
        executable = root / "build" / "pe-plo4-certify"
        manifest = root / "research" / "tree.json"
        profile = root / "research" / "hybrids" / "profile.json"
        executable.parent.mkdir(parents=True)
        manifest.parent.mkdir(parents=True)
        profile.parent.mkdir(parents=True)
        executable.write_bytes(b"not executed")
        manifest.write_text("{}", encoding="utf-8")
        profile.write_text("{}", encoding="utf-8")
        arguments.append(_certifier_argv(
            root, executable, manifest, profile, "range0", "range1"
        ))
    assert arguments[0] == arguments[1]
    assert str(tmp_path) not in " ".join(arguments[0])


def test_certifier_loads_only_expected_profiles_with_matrix_policy_hashes(tmp_path):
    matrix, source_profiles = _matrix_and_profile_dir()
    candidate_ids = list(matrix["intervention_count"])
    model_id = matrix["model_set"][0]
    narrowed = copy.deepcopy(matrix)
    narrowed["model_set"] = [model_id]
    narrowed["candidate_ev_by_model_chips"] = {
        candidate: {model_id: matrix["candidate_ev_by_model_chips"][candidate][model_id]}
        for candidate in candidate_ids
    }
    narrowed["combined_policy_hashes"] = {
        candidate: {model_id: matrix["combined_policy_hashes"][candidate][model_id]}
        for candidate in candidate_ids
    }
    artifact_dir = tmp_path / "artifacts"
    profile_dir = artifact_dir / "combined-profiles"
    profile_dir.mkdir(parents=True)
    for candidate in candidate_ids:
        name = f"hybrid-{candidate}__vs__{model_id}.json"
        shutil.copyfile(source_profiles / name, profile_dir / name)

    jobs = _load_profile_jobs(narrowed, artifact_dir)
    assert len(jobs) == len(candidate_ids)

    stale = profile_dir / "hybrid-target_solver__vs__target_solver_seat0.json"
    stale.write_text("{}\n", encoding="utf-8")
    with pytest.raises(SolverProfileError, match="exact expected candidate/model set"):
        _load_profile_jobs(narrowed, artifact_dir)
    stale.unlink()

    first = profile_dir / f"hybrid-{candidate_ids[0]}__vs__{model_id}.json"
    profile = json.loads(first.read_text(encoding="utf-8"))
    profile["strategy_hash"] = "sha256:" + "0" * 64
    first.write_text(json.dumps(profile), encoding="utf-8")
    with pytest.raises(SolverProfileError, match="combined profile hash differs"):
        _load_profile_jobs(narrowed, artifact_dir)
    profile["strategy_hash"] = matrix["combined_policy_hashes"][candidate_ids[0]][model_id]
    profile["decisions"][0]["probabilities"][0][0] += 0.125
    first.write_text(json.dumps(profile), encoding="utf-8")
    with pytest.raises(SolverProfileError, match="combined profile content differs"):
        _load_profile_jobs(narrowed, artifact_dir)


@pytest.mark.parametrize("defect", ["missing_candidate", "duplicate_model", "missing_ev"])
def test_certificate_pair_set_rejects_incomplete_or_duplicate_inputs(defect):
    matrix, _ = _matrix_and_profile_dir()
    if defect == "missing_candidate":
        del matrix["intervention_count"]["A"]
    elif defect == "duplicate_model":
        matrix["model_set"].append(matrix["model_set"][0])
    else:
        del matrix["candidate_ev_by_model_chips"]["A"][matrix["model_set"][0]]
    with pytest.raises(SolverProfileError):
        _expected_certificate_pairs(matrix)


def _scratch_certification_root(root: Path, output_name="hybrids",
                                build_path="build/release/tools"):
    source_matrix, source_profiles = _matrix_and_profile_dir()
    model_id = source_matrix["model_set"][0]
    source_profile = json.loads(
        (source_profiles / f"hybrid-A__vs__{model_id}.json").read_text()
    )
    candidate_ids = list(source_matrix["intervention_count"])
    artifact_dir = root / "research" / output_name
    profile_dir = artifact_dir / "combined-profiles"
    profile_dir.mkdir(parents=True)
    for candidate in candidate_ids:
        profile_path = profile_dir / f"hybrid-{candidate}__vs__{model_id}.json"
        profile_path.write_text(json.dumps(source_profile), encoding="utf-8")

    manifest = {
        "tree_hash": source_profile["tree_hash"],
        "ranges": [{"hash": value} for value in source_profile["range_hashes"]],
        "pot": 1000,
        "rake": {"fraction": 0},
    }
    manifest_path = (root / "research" / "strategy_generalization" / "results" /
                     "fixed-opponent-plo4-v1" /
                     "plo4-solver-two-raise-1-tree-manifest.json")
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    build_dir = root / build_path
    build_dir.mkdir(parents=True)
    executable = build_dir / "pe-plo4-certify"
    executable.write_bytes(b"mock executable")
    executable.chmod(0o755)

    values = {candidate: 100.0 + index for index, candidate in enumerate(candidate_ids)}
    values["target_category_argmax"] = values["none"]
    matrix = {
        "schema": "pe-hybrid-policy-ev-matrix/v1",
        "evaluation_kind": "test",
        "hero_seat": 1,
        "model_set": [model_id],
        "candidate_ev_by_model_chips": {
            candidate: {model_id: value} for candidate, value in values.items()
        },
        "intervention_count": source_matrix["intervention_count"],
        "combined_policy_hashes": {
            candidate: {model_id: source_profile["strategy_hash"]}
            for candidate in candidate_ids
        },
        "candidate_policy_hashes": {
            candidate: source_profile["strategy_hash"] for candidate in candidate_ids
        },
        "manifest_hash": _canonical_digest(manifest),
        "ranges_sha256": [
            hashlib.sha256(value.encode("utf-8")).hexdigest()
            for value in (
                "AsAhQsQh:1,AcAdJcTh:0.5,KhKc9s9c:2,7c7d5h4c:1",
                "AcAhKcKh:1,QcQdJdJh:2,9h9d7s7h:1,5c5d4h2c:0.5",
            )
        ],
        "intervention_provenance": {},
    }
    matrix_path = artifact_dir / "hybrid-policy-ev-matrix-v1.json"
    matrix_path.write_text(json.dumps(matrix), encoding="utf-8")
    return artifact_dir, executable, manifest


@pytest.mark.parametrize("build_path", ["build/release/tools", "build-economic/tools"])
def test_certification_is_idempotent_and_checkout_path_independent(tmp_path, build_path):
    ledgers = []
    for name, output_name in (("checkout-a", "hybrids"),
                              ("checkout-b", "alternate-output/location")):
        root = tmp_path / name
        root.mkdir()
        artifact_dir, executable, manifest = _scratch_certification_root(root, output_name, build_path)

        def fake_run(argv, *, cwd, timeout,
                     root=root, artifact_dir=artifact_dir, manifest=manifest):
            assert cwd == root
            assert argv[0] == f"./{build_path}/pe-plo4-certify"
            profile_path = root / argv[argv.index("--frozen-strategy") + 1]
            assert profile_path.parent == root / "build/hybrid-certification-inputs-v1"
            profile = json.loads(profile_path.read_text(encoding="utf-8"))
            stem = profile_path.stem.removeprefix("hybrid-")
            candidate, model = stem.split("__vs__", 1)
            matrix = json.loads(
                (artifact_dir / "hybrid-policy-ev-matrix-v1.json").read_text()
            )
            expected = matrix["candidate_ev_by_model_chips"][candidate][model]
            certificate = {
                "schema": "pe-plo4-tree-certification/v1",
                "verdict": "certified",
                "converged": True,
                "mode": "exact",
                "guarantee": "nash",
                "exactness_scope": {"br_mode": "exact_best_response",
                                    "all_legal_deviations": True},
                "strategy_hash": profile["strategy_hash"],
                "tree_hash": manifest["tree_hash"],
                "range_hashes": [entry["hash"] for entry in manifest["ranges"]],
                "policy_value": {"chips": [manifest["pot"] - expected, expected]},
                "input": {
                    "tree_manifest": argv[argv.index("--tree-manifest") + 1],
                    "frozen_strategy": argv[argv.index("--frozen-strategy") + 1],
                },
            }
            return SimpleNamespace(stdout=json.dumps(certificate), returncode=0)

        with patch("solver_profiles.run_native_process", side_effect=fake_run):
            first = certify(root, artifact_dir, executable, workers=1)
            second = certify(root, artifact_dir, executable, workers=1)
        assert first["source_matrix_sha256"] == second["source_matrix_sha256"]
        assert first["certificates"] == second["certificates"]
        ledgers.append(first)

    assert ledgers[0]["certificates"] == ledgers[1]["certificates"]


def test_certification_rejects_noncanonical_executable_before_writing(tmp_path):
    artifact_dir, executable, _ = _scratch_certification_root(tmp_path)
    alternate = tmp_path / "build/other/pe-plo4-certify"
    alternate.parent.mkdir()
    shutil.copy2(executable, alternate)
    with pytest.raises(SolverProfileError, match="release or economic build"):
        certify(tmp_path, artifact_dir, alternate, workers=1)
    assert not (artifact_dir / "native-certificates").exists()


@pytest.mark.parametrize("override", [
    {"verdict": "rejected"},
    {"mode": "sampled"},
    {"guarantee": "heuristic"},
    {"exactness_scope": None},
    {"exactness_scope": {"br_mode": "exact_best_response", "all_legal_deviations": False}},
    {"exactness_scope": {"br_mode": "sampled", "all_legal_deviations": True}},
    {"policy_value": {"chips": [0.0, 0.0]}},
    {"strategy_hash": "sha256:" + "0" * 64},
    {"tree_hash": "sha256:" + "0" * 64},
    {"range_hashes": ["sha256:" + "0" * 64, "sha256:" + "1" * 64]},
    {"converged": False},
])
def test_certification_rejects_certificates_without_exact_scope(tmp_path, override):
    artifact_dir, executable, manifest = _scratch_certification_root(tmp_path)
    matrix = json.loads((artifact_dir / "hybrid-policy-ev-matrix-v1.json").read_text())

    def fake_run(argv, *, cwd, timeout):
        profile_path = tmp_path / argv[argv.index("--frozen-strategy") + 1]
        profile = json.loads(profile_path.read_text(encoding="utf-8"))
        candidate, model = profile_path.stem.removeprefix("hybrid-").split("__vs__", 1)
        expected = matrix["candidate_ev_by_model_chips"][candidate][model]
        certificate = {
            "schema": "pe-plo4-tree-certification/v1",
            "verdict": "certified",
            "converged": True,
            "mode": "exact",
            "guarantee": "nash",
            "exactness_scope": {"br_mode": "exact_best_response",
                                "all_legal_deviations": True},
            "strategy_hash": profile["strategy_hash"],
            "tree_hash": manifest["tree_hash"],
            "range_hashes": [entry["hash"] for entry in manifest["ranges"]],
            "policy_value": {"chips": [manifest["pot"] - expected, expected]},
            "input": {},
        }
        certificate.update(override)
        return SimpleNamespace(stdout=json.dumps(certificate), returncode=0)

    expected_error = (
        "native certification failed" if "verdict" in override or "converged" in override else
        "do not conserve the root pot" if "policy_value" in override else
        "native policy identity" if "strategy_hash" in override else
        "native tree identity" if "tree_hash" in override else
        "native ordered-range identity" if "range_hashes" in override else
        "exact best response"
    )
    with patch("solver_profiles.run_native_process", side_effect=fake_run), \
            pytest.raises(SolverProfileError, match=expected_error):
        certify(tmp_path, artifact_dir, executable, workers=1)


def test_certification_rejects_executable_changed_during_invocation(tmp_path):
    artifact_dir, executable, _ = _scratch_certification_root(tmp_path)

    def replace_binary(*args, **kwargs):
        executable.write_bytes(b"replaced executable")
        return SimpleNamespace(returncode=0, stdout="{}")

    with patch("solver_profiles.run_native_process", side_effect=replace_binary), \
            pytest.raises(SolverProfileError, match="native certifier changed"):
        certify(tmp_path, artifact_dir, executable, workers=1)


def test_certification_reports_native_execution_failure(tmp_path):
    artifact_dir, executable, _ = _scratch_certification_root(tmp_path)
    with patch("solver_profiles.run_native_process", side_effect=OSError("failed")), \
            pytest.raises(SolverProfileError, match="native certifier execution failed"):
        certify(tmp_path, artifact_dir, executable, workers=1)


@pytest.mark.parametrize("generation,has_control_hashes", [
    (None, True),
    ("hybrid-policy-discovery-v5", True),
    ("hybrid-policy-discovery-v4", False),
])
def test_control_rows_carry_their_policy_hash_except_in_published_generations(
        tmp_path, generation, has_control_hashes):
    published = ROOT / "research/strategy_generalization/results/hybrid-policy-discovery-v1"
    matrix = json.loads((published / "hybrid-policy-ev-matrix-v1.json").read_text())
    if generation is not None:
        matrix["artifact_generation"] = generation
    (tmp_path / "hybrid-policy-ev-matrix-v1.json").write_text(json.dumps(matrix))
    regenerate_delta_reports(tmp_path, root=tmp_path)
    with (tmp_path / "hybrid-policy-ev-matrix.csv").open(newline="") as handle:
        hashes = {row["candidate"]: row["candidate_policy_sha256"]
                  for row in csv.DictReader(handle)}
    for control, source_hash in matrix["source_policy_hashes"].items():
        assert hashes[control] == (source_hash if has_control_hashes else "")
    assert hashes["A"] == matrix["candidate_policy_hashes"]["A"]


def test_subset_enumeration_is_unique_and_complete():
    from hybrid_policy_discovery import SUBSETS

    assert len(SUBSETS) == len(set(SUBSETS)) == 8


def test_duplicate_model_id_is_rejected():
    with pytest.raises(SolverProfileError, match="unique model"):
        _expected_certificate_pairs({
            "intervention_count": dict.fromkeys(("none", "A", "B", "C", "AB", "AC", "BC", "ABC"), 1),
            "model_set": ["m", "m"],
            "candidate_ev_by_model_chips": {},
            "combined_policy_hashes": {},
        })


def test_failed_native_job_does_not_publish_partial_certificates(tmp_path, monkeypatch):
    import certify_hybrid_policy_discovery as module

    artifact_dir, executable, manifest = _scratch_certification_root(tmp_path)
    cert_dir = artifact_dir / "native-certificates"
    cert_dir.mkdir()
    previous = cert_dir / "previous.json"
    previous.write_bytes(b"previous generation")
    original_matrix = (artifact_dir / "hybrid-policy-ev-matrix-v1.json").read_bytes()
    calls = []

    def fail_second(command, **kwargs):
        calls.append(command)
        if len(calls) == 2:
            raise SolverProfileError("timed out")
        profile = json.loads((tmp_path / command[command.index("--frozen-strategy") + 1]).read_text())
        matrix = json.loads(original_matrix)
        stem = Path(command[command.index("--frozen-strategy") + 1]).stem.removeprefix("hybrid-")
        candidate, model = stem.split("__vs__", 1)
        expected = matrix["candidate_ev_by_model_chips"][candidate][model]
        return {
            "schema": "pe-plo4-tree-certification/v1", "verdict": "certified",
            "converged": True, "mode": "exact", "guarantee": "nash",
            "exactness_scope": {"br_mode": "exact_best_response", "all_legal_deviations": True},
            "strategy_hash": profile["strategy_hash"], "tree_hash": manifest["tree_hash"],
            "range_hashes": [entry["hash"] for entry in manifest["ranges"]],
            "policy_value": {"chips": [manifest["pot"] - expected, expected]},
        }

    monkeypatch.setattr(module, "_run_json", fail_second)
    with pytest.raises(SolverProfileError, match="timed out"):
        certify(tmp_path, artifact_dir, executable, workers=1)
    assert len(calls) >= 2
    assert list(cert_dir.iterdir()) == [previous]
    assert previous.read_bytes() == b"previous generation"
    assert (artifact_dir / "hybrid-policy-ev-matrix-v1.json").read_bytes() == original_matrix
    assert not (tmp_path / "build/.hybrid-certification.lock").exists()


def test_staging_symlink_cannot_escape_repository(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    artifact_dir, executable, _ = _scratch_certification_root(root)
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "build/hybrid-certification-inputs-v1").symlink_to(outside, target_is_directory=True)
    with pytest.raises(SolverProfileError, match="staging directory escapes"):
        certify(root, artifact_dir, executable, workers=1)
    assert not list(outside.iterdir())
    assert not (root / "build/.hybrid-certification.lock").exists()


def test_removed_binary_is_reported_as_certifier_error(tmp_path):
    artifact_dir, executable, _ = _scratch_certification_root(tmp_path)

    def remove_binary(*args, **kwargs):
        executable.unlink()
        return SimpleNamespace(returncode=0, stdout="{}")

    with patch("solver_profiles.run_native_process", side_effect=remove_binary), \
            pytest.raises(SolverProfileError, match="native certifier changed during"):
        certify(tmp_path, artifact_dir, executable, workers=1)


def test_certification_reports_native_timeout_and_releases_lock(tmp_path):
    artifact_dir, executable, _ = _scratch_certification_root(tmp_path)

    def timeout_run(command, **kwargs):
        assert kwargs["timeout"] == 3600
        raise SolverProfileError("hybrid certifier timed out")

    with patch("certify_hybrid_policy_discovery._run_json", side_effect=timeout_run), \
            pytest.raises(SolverProfileError, match="timed out"):
        certify(tmp_path, artifact_dir, executable, workers=1)
    assert not (tmp_path / "build/.hybrid-certification.lock").exists()


def test_before_binary_identity(tmp_path):
    artifact, executable, _ = _scratch_certification_root(tmp_path)
    digest = cert_module._digest
    calls = []

    def changed(path):
        value = digest(path)
        if path == executable:
            calls.append(path)
            if len(calls) > 1:
                return "0" * 64
        return value

    with (
        patch.object(cert_module, "_digest", side_effect=changed),
        patch.object(cert_module, "_run_json") as runner,
        pytest.raises(cert_module.SolverProfileError, match="changed before"),
    ):
        cert_module.certify(tmp_path, artifact, executable, workers=1)
    runner.assert_not_called()


@pytest.mark.parametrize(("field", "message"), [
    ("manifest_hash", "tree manifest identity"),
    ("ranges_sha256", "ordered range identities"),
])
def test_input_identity(tmp_path, field, message):
    artifact, executable, _ = _scratch_certification_root(tmp_path)
    path = artifact / "hybrid-policy-ev-matrix-v1.json"
    matrix = json.loads(path.read_text())
    matrix[field] = "incorrect"
    path.write_text(json.dumps(matrix))
    with pytest.raises(cert_module.SolverProfileError, match=message):
        cert_module.certify(tmp_path, artifact, executable, workers=1)


def test_native_argv_contract(tmp_path):
    exe, tree, profile = (tmp_path / name for name in ("tool", "tree", "profile"))
    for path in (exe, tree, profile):
        path.write_text("{}")
    args = cert_module._certifier_argv(tmp_path, exe, tree, profile, "a", "b")
    assert args == ["./tool", "--tree-manifest", "tree", "--frozen-strategy", "profile",
                    "--range0", "a", "--range1", "b", "--max-iterations", "64"]


def test_certification_obeys_existing_lock(tmp_path, monkeypatch):
    artifact, executable, _ = _scratch_certification_root(tmp_path)
    lock = tmp_path / "build/.hybrid-certification.lock"
    lock.mkdir()
    monkeypatch.setattr(cert_module, "_CERTIFICATION_LOCK_TIMEOUT", 0)
    with pytest.raises(cert_module.SolverProfileError, match="lock timed out"):
        cert_module.certify(tmp_path, artifact, executable, workers=1)
    assert lock.is_dir()


def test_native_ev_tolerance(tmp_path):
    artifact, executable, manifest = _scratch_certification_root(tmp_path)
    matrix = json.loads((artifact / "hybrid-policy-ev-matrix-v1.json").read_text())

    def fake(command, **kwargs):
        path = tmp_path / command[command.index("--frozen-strategy") + 1]
        profile = json.loads(path.read_text())
        candidate, model = path.stem.removeprefix("hybrid-").split("__vs__", 1)
        value = matrix["candidate_ev_by_model_chips"][candidate][model] + 1e-6
        return {"schema": "pe-plo4-tree-certification/v1", "verdict": "certified",
                "converged": True, "mode": "exact", "guarantee": "nash",
                "exactness_scope": {"br_mode": "exact_best_response", "all_legal_deviations": True},
                "strategy_hash": profile["strategy_hash"], "tree_hash": manifest["tree_hash"],
                "range_hashes": [entry["hash"] for entry in manifest["ranges"]],
                "policy_value": {"chips": [manifest["pot"] - value, value]}}

    with (
        patch.object(cert_module, "_run_json", side_effect=fake),
        pytest.raises(cert_module.SolverProfileError, match="EV mismatch"),
    ):
        cert_module.certify(tmp_path, artifact, executable, workers=1)
