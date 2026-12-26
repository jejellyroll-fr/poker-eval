"""Synthetic platform path regression tests for the hybrid certifier."""

import hashlib
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research/strategy_generalization"))
import certify_hybrid_policy_discovery as certification
import native_process
from solver_profiles import SolverProfileError, canonical_profile_hash


@pytest.mark.parametrize("build", ["build/release/tools", "build-economic/tools"])
def test_windows_certify_accepts_native_exe_before_dispatch(tmp_path, monkeypatch, build):
    executable = tmp_path / build / "pe-plo4-certify.exe"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"synthetic executable")
    executable.chmod(0o755)
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    # Replace the module's OS view only. pathlib continues using the host OS.
    monkeypatch.setattr(native_process, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(certification, "_certify", lambda root, directory, path, **kwargs: {"path": path})
    assert certification.certify(tmp_path, artifacts, executable)["path"] == executable.resolve()


@pytest.mark.parametrize("platform", ["posix", "nt"])
@pytest.mark.parametrize("build", ["build/release/tools", "build-economic/tools"])
def test_platform_build_paths_are_consistent(tmp_path, monkeypatch, platform, build):
    monkeypatch.setattr(native_process, "os", SimpleNamespace(name=platform))
    name = "pe-plo4-certify.exe" if platform == "nt" else "pe-plo4-certify"
    executable = tmp_path / build / name
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"synthetic")
    executable.chmod(0o755)
    assert certification._validated_certifier(tmp_path, executable) == executable.resolve()


@pytest.mark.parametrize("platform,name", [
    ("nt", "pe-plo4-certify"),
    ("posix", "pe-plo4-certify.exe"),
    ("nt", "pe-plo4-certify.exe.bak"),
    ("posix", "pe-plo4-certify-other"),
])
def test_platform_rejects_unexpected_names(tmp_path, monkeypatch, platform, name):
    monkeypatch.setattr(native_process, "os", SimpleNamespace(name=platform))
    executable = tmp_path / "build/release/tools" / name
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"synthetic")
    executable.chmod(0o755)
    with pytest.raises(SolverProfileError, match="release or economic build"):
        certification._validated_certifier(tmp_path, executable)


@pytest.mark.parametrize("defect", ["missing", "directory", "outside", "wrong_build", "alias"])
def test_certifier_rejects_invalid_paths(tmp_path, defect):
    root = tmp_path / "repo"
    root.mkdir()
    allowed = root / "build/release/tools" / native_process.native_certifier_name()
    allowed.parent.mkdir(parents=True)
    if defect == "missing":
        path = allowed
    elif defect == "directory":
        allowed.mkdir()
        path = allowed
    elif defect == "alias":
        allowed.write_bytes(b"synthetic")
        allowed.chmod(0o755)
        path = root / "alias"
        try:
            path.symlink_to(allowed)
        except OSError as error:
            pytest.skip(f"symlink creation unavailable: {error}")
    else:
        parent = tmp_path / "outside" if defect == "outside" else root / "build/other/tools"
        parent.mkdir(parents=True)
        path = parent / allowed.name
        path.write_bytes(b"synthetic")
        path.chmod(0o755)
    with pytest.raises(SolverProfileError):
        certification._validated_certifier(root, path)


def test_certifier_rejects_redirected_build_directory(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    executable = outside / native_process.native_certifier_name()
    executable.write_bytes(b"synthetic")
    executable.chmod(0o755)
    build = root / "build/release"
    build.parent.mkdir()
    try:
        build.symlink_to(outside, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"symlink creation unavailable: {error}")
    with pytest.raises(SolverProfileError):
        certification._validated_certifier(root, build / "tools" / executable.name)


@pytest.mark.parametrize("redirect", ["file", "parent"])
def test_artifact_json_rejects_redirected_paths(tmp_path, redirect):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "matrix.json").write_text('{"valid":true}', encoding="utf-8")
    link = tmp_path / "link"
    try:
        if redirect == "file":
            link.symlink_to(outside / "matrix.json")
            path = link
        else:
            link.symlink_to(outside, target_is_directory=True)
            path = link / "matrix.json"
    except OSError as error:
        pytest.skip(f"symlink creation unavailable: {error}")
    with pytest.raises(SolverProfileError, match="redirected"):
        certification._read(path)


def test_certification_rejects_redirected_matrix_before_dispatch(tmp_path):
    executable = tmp_path / "build/release/tools" / native_process.native_certifier_name()
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"synthetic executable")
    executable.chmod(0o755)
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text('{"valid":true}', encoding="utf-8")
    try:
        (artifacts / "hybrid-policy-ev-matrix-v4.json").symlink_to(outside)
    except OSError as error:
        pytest.skip(f"symlink creation unavailable: {error}")
    with pytest.raises(SolverProfileError, match="redirected"):
        certification.certify(tmp_path, artifacts, executable)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO unavailable")
def test_artifact_json_rejects_fifo_without_opening_it(tmp_path):
    fifo = tmp_path / "matrix.json"
    os.mkfifo(fifo)
    with pytest.raises(SolverProfileError, match="regular file"):
        certification._read(fifo)


@pytest.mark.parametrize("build", ["build/release/tools", "build-economic/tools"])
@pytest.mark.parametrize("entrypoint", ["certify", "_certify"])
def test_synthetic_windows_certification(tmp_path, monkeypatch, build, entrypoint):
    """Exercise both validation layers without executing an economic binary."""
    monkeypatch.setattr(native_process, "os", SimpleNamespace(name="nt"))
    executable = tmp_path / build / "pe-plo4-certify.exe"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"synthetic executable")
    executable.chmod(0o755)
    artifacts = tmp_path / "synthetic-artifacts"
    profiles = artifacts / "combined-profiles"
    profiles.mkdir(parents=True)
    manifest_path = (tmp_path / "research/strategy_generalization/results/fixed-opponent-plo4-v1/"
                     "plo4-solver-two-raise-1-tree-manifest.json")
    manifest_path.parent.mkdir(parents=True)
    ranges = (
        "AsAhQsQh:1,AcAdJcTh:0.5,KhKc9s9c:2,7c7d5h4c:1",
        "AcAhKcKh:1,QcQdJdJh:2,9h9d7s7h:1,5c5d4h2c:0.5",
    )
    range_hashes = [hashlib.sha256(value.encode()).hexdigest() for value in ranges]
    manifest = {"tree_hash": "synthetic-tree", "ranges": [{"hash": h} for h in range_hashes],
                "pot": 100, "rake": {"fraction": 0}}
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    profile = {"schema": "pe-plo4-frozen-strategy/v1", "tree_hash": manifest["tree_hash"],
               "range_hashes": range_hashes, "board": ["As", "Kh", "Qd", "Jc", "2s"],
               "combo_width": 1, "decisions": [], "averaging": "synthetic",
               "quantization": "synthetic"}
    profile["strategy_hash"] = canonical_profile_hash(profile)
    candidates = ("none", "A", "B", "C", "AB", "AC", "BC", "ABC")
    for candidate in candidates:
        (profiles / f"hybrid-{candidate}__vs__model.json").write_text(json.dumps(profile), encoding="utf-8")
    matrix = {
        "schema": "synthetic", "evaluation_kind": "test", "hero_seat": 1,
        "model_set": ["model"], "intervention_count": dict.fromkeys(candidates, 0),
        "candidate_ev_by_model_chips": {**{c: {"model": 40.0} for c in candidates},
                                        "target_category_argmax": {"model": 40.0}},
        "combined_policy_hashes": {c: {"model": profile["strategy_hash"]} for c in candidates},
        "manifest_hash": certification._canonical_digest(manifest), "ranges_sha256": range_hashes,
    }
    (artifacts / "hybrid-policy-ev-matrix-v1.json").write_text(json.dumps(matrix), encoding="utf-8")
    calls = []

    def fake_run(command, *, cwd, timeout, label):
        calls.append(command)
        assert cwd == tmp_path
        assert command[0] == f"./{build}/pe-plo4-certify.exe"
        assert timeout > 0
        return {"schema": "pe-plo4-tree-certification/v1", "verdict": "certified",
                "converged": True, "mode": "exact", "guarantee": "nash",
                "exactness_scope": {"br_mode": "exact_best_response", "all_legal_deviations": True},
                "strategy_hash": profile["strategy_hash"], "tree_hash": manifest["tree_hash"],
                "range_hashes": range_hashes, "policy_value": {"chips": [60, 40]}}

    monkeypatch.setattr(certification, "_run_json", fake_run)
    result = getattr(certification, entrypoint)(tmp_path, artifacts, executable, workers=1)
    assert result["all_certified"] is True
    assert result["native_certificate_count"] == len(calls) == 8
    assert len(list((artifacts / "native-certificates").glob("*.json"))) == 8


@pytest.mark.parametrize("redirect", ["directory", "file"])
def test_combined_profiles_rejects_redirects(tmp_path, redirect):
    candidates = ("none", "A", "B", "C", "AB", "AC", "BC", "ABC")
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    profiles = artifacts / "combined-profiles"
    try:
        if redirect == "directory":
            profiles.symlink_to(outside, target_is_directory=True)
        else:
            profiles.mkdir()
        for candidate in candidates:
            path = profiles / f"hybrid-{candidate}__vs__model.json"
            if redirect == "file" and candidate == "A":
                target = outside / "profile.json"
                target.write_text("{}", encoding="utf-8")
                path.symlink_to(target)
            else:
                path.write_text("{}", encoding="utf-8")
    except OSError as error:
        pytest.skip(f"symlink creation unavailable: {error}")
    matrix = {
        "intervention_count": dict.fromkeys(candidates, 0), "model_set": ["model"],
        "candidate_ev_by_model_chips": {c: {"model": 0} for c in candidates},
        "combined_policy_hashes": {c: {"model": "0" * 64} for c in candidates},
    }
    with pytest.raises(SolverProfileError, match="must not be redirected"):
        certification._load_profile_jobs(matrix, artifacts)
