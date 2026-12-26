"""Generate and verify native certificates for the hybrid EV matrix."""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import io
import json
import math
import os
import shutil
import stat
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from hybrid_policy_discovery import summarize_candidate_economics
from native_process import NativeProcessError, native_certifier_paths, strict_json
from solver_profiles import (
    SolverProfileError,
    _require,
    _run_json,
    canonical_profile_hash,
)

_CERTIFICATION_LOCK_TIMEOUT = 300.0
# Bound native exact searches independently of the staging lock.
_NATIVE_CERTIFIER_TIMEOUT_SECONDS = 3600


def _atomic_write(path: Path, contents: bytes) -> None:
    """Publish a complete file or leave the previous version intact."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(contents)
            handle.flush()
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _publish_files(root: Path, files: list[tuple[Path, bytes]]) -> None:
    """Stage a report set and restore previous files if publication fails."""
    stage = Path(tempfile.mkdtemp(prefix=".hybrid-publish-", dir=root))
    published: list[tuple[Path, Path | None]] = []
    keep_stage = False
    try:
        staged = []
        for index, (destination, contents) in enumerate(files):
            _require(destination.is_relative_to(root) and destination.resolve() == destination,
                     "report destination is redirected")
            _require(not destination.exists() or destination.is_file(),
                     "report destination is not a regular file")
            backup = None
            if destination.exists():
                backup = stage / f"old-{index}"
                shutil.copy2(destination, backup)
            new = stage / f"new-{index}"
            _atomic_write(new, contents)
            staged.append((destination, new, backup))
        try:
            for destination, new, backup in staged:
                os.replace(new, destination)
                published.append((destination, backup))
        except BaseException:
            rollback_errors = []
            for destination, backup in reversed(published):
                try:
                    if backup is None:
                        destination.unlink(missing_ok=True)
                    else:
                        os.replace(backup, destination)
                except OSError as error:
                    rollback_errors.append(error)
            if rollback_errors:
                keep_stage = True
                raise SolverProfileError(
                    f"report rollback failed; recovery files retained at {stage}"
                ) from rollback_errors[0]
            raise
    finally:
        if not keep_stage:
            shutil.rmtree(stage, ignore_errors=True)


def _publish_reports(matrix: dict[str, Any], matrix_path: Path,
                     certificates: list[tuple[Path, bytes]]) -> None:
    """Prepare all derived reports before replacing any published file."""
    directory = matrix_path.parent
    with tempfile.TemporaryDirectory(prefix=".hybrid-summary-", dir=directory) as temporary:
        summary = Path(temporary)
        _write_summary_files(matrix, summary)
        files = list(certificates)
        files.append((matrix_path, (json.dumps(matrix, indent=2, sort_keys=True,
                                               allow_nan=False) + "\n").encode("utf-8")))
        for name in ("hybrid-policy-ev-matrix.csv", "hybrid-policy-intervention-attribution.csv",
                     "hybrid-policy-ev-matrix.md", "hybrid-policy-ev-delta.svg"):
            files.append((directory / name, (summary / name).read_bytes()))
        _publish_files(directory, files)


@contextmanager
def _atomic_text_writer(path: Path):
    with io.StringIO(newline="") as handle:
        yield handle
        _atomic_write(path, handle.getvalue().encode("utf-8"))


@contextmanager
def _certification_lock(root: Path):
    """Serialize users of the stable native staging path across processes."""
    build = root / "build"
    _require(build.resolve() == build, "build directory is redirected")
    build.mkdir(exist_ok=True)
    _require(build.resolve() == build, "build directory is redirected")
    lock = build / ".hybrid-certification.lock"
    deadline = time.monotonic() + _CERTIFICATION_LOCK_TIMEOUT
    while True:
        try:
            lock.mkdir(mode=0o700)
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise SolverProfileError(
                    "native certification lock timed out; inspect the active or stale lock"
                ) from None
            time.sleep(0.1)
    try:
        yield
    finally:
        lock.rmdir()


def _read(path: Path) -> dict[str, Any]:
    try:
        supplied = path.absolute()
        _require(path.resolve(strict=True) == supplied, "artifact JSON path is redirected")
        _require(path.is_file(), "artifact JSON path is not a regular file")
        flags = (os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
                 | getattr(os, "O_BINARY", 0))
        with os.fdopen(os.open(path, flags), "rb") as handle:
            identity = os.fstat(handle.fileno())
            _require(stat.S_ISREG(identity.st_mode)
                     and path.resolve(strict=True) == supplied
                     and os.path.samestat(identity, path.lstat()),
                     "artifact JSON path is redirected or not a regular file")
            return strict_json(handle.read().decode("utf-8"))
    except NativeProcessError as error:
        raise SolverProfileError(f"invalid artifact JSON: {error}") from error
    except UnicodeError as error:
        raise SolverProfileError("artifact JSON is not UTF-8") from error
    except (OSError, RuntimeError) as error:
        raise SolverProfileError("artifact JSON path is invalid") from error


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _verify_executable(path: Path, expected: str, phase: str) -> None:
    try:
        actual = _digest(path)
    except OSError as error:
        raise SolverProfileError(f"native certifier changed {phase} execution") from error
    _require(actual == expected, f"native certifier changed {phase} execution")


def _validated_certifier(root: Path, path: Path) -> Path:
    """Accept only the platform's regular, executable file at an approved build path."""
    allowed = native_certifier_paths(root)
    try:
        # Check the supplied path as well as its target to reject aliases and
        # redirected build directories, including junctions resolved by pathlib.
        supplied = path.absolute()
        resolved = path.resolve(strict=True)
        valid = (supplied in allowed and resolved == supplied and resolved.is_file()
                 and os.access(resolved, os.X_OK))
    except (OSError, RuntimeError) as error:
        raise SolverProfileError("native certifier path is invalid") from error
    _require(valid, "native certifier must be the release or economic build under the repository root")
    return resolved


def _canonical_digest(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _source_matrix_digest(matrix: dict[str, Any]) -> str:
    """Digest immutable matrix inputs, excluding derived reports and cert output."""
    derived_fields = {
        "native_certificates", "delta_vs_argmax_chips",
        "absolute_delta_vs_argmax_chips", "delta_semantics", "weak_dominance",
        "finite_model_ev_equivalence_classes", "report_correction",
    }
    source = {key: value for key, value in matrix.items() if key not in derived_fields}
    return _canonical_digest(source)


def _expected_certificate_pairs(matrix: dict[str, Any]) -> set[tuple[str, str]]:
    expected_candidates = {"none", "A", "B", "C", "AB", "AC", "BC", "ABC"}
    candidates = matrix.get("intervention_count")
    models = matrix.get("model_set")
    matrix_values = matrix.get("candidate_ev_by_model_chips")
    combined_hashes = matrix.get("combined_policy_hashes")
    _require(isinstance(candidates, dict) and candidates,
             "intervention candidate identities are required")
    _require(set(candidates) == expected_candidates,
             "all eight declared hybrid intervention candidates are required")
    _require(isinstance(models, list) and models and len(set(models)) == len(models),
             "unique model identities are required")
    _require(isinstance(matrix_values, dict) and isinstance(combined_hashes, dict),
             "candidate EV and combined policy matrices are required")
    _require(set(candidates) <= set(matrix_values),
             "intervention candidates are absent from the EV matrix")
    _require(set(candidates) <= set(combined_hashes),
             "intervention candidates are absent from combined policy hashes")
    expected: set[tuple[str, str]] = set()
    for candidate_id in candidates:
        candidate_values = matrix_values[candidate_id]
        candidate_hashes = combined_hashes[candidate_id]
        _require(isinstance(candidate_values, dict) and set(candidate_values) == set(models),
                 f"candidate EV row is incomplete: {candidate_id}")
        _require(isinstance(candidate_hashes, dict) and set(candidate_hashes) == set(models),
                 f"combined policy hash row is incomplete: {candidate_id}")
        for model_id in models:
            value = float(candidate_values[model_id])
            digest = candidate_hashes[model_id]
            _require(math.isfinite(value), f"candidate EV is nonfinite: {candidate_id}/{model_id}")
            bare_digest = digest.removeprefix("sha256:") if isinstance(digest, str) else ""
            _require(len(bare_digest) == 64 and
                     all(character in "0123456789abcdef" for character in bare_digest),
                     f"combined policy hash is malformed: {candidate_id}/{model_id}")
            expected.add((candidate_id, model_id))
    return expected


def _load_profile_jobs(
    matrix: dict[str, Any], artifact_dir: Path
) -> list[tuple[Path, str, str, float, str]]:
    """Require the precise candidate-by-model profile set and identities."""
    expected = _expected_certificate_pairs(matrix)
    profile_dir = artifact_dir / "combined-profiles"
    _require(profile_dir.is_dir() and profile_dir.resolve() == profile_dir.absolute(),
             "combined profile directory must not be redirected")
    expected_names = {
        f"hybrid-{candidate_id}__vs__{model_id}.json"
        for candidate_id, model_id in expected
    }
    actual_names = {path.name for path in profile_dir.glob("*.json")}
    _require(actual_names == expected_names,
             "combined profile files do not match the exact expected candidate/model set")
    jobs = []
    for candidate_id, model_id in sorted(expected):
        profile_path = profile_dir / f"hybrid-{candidate_id}__vs__{model_id}.json"
        _require(profile_path.is_file() and profile_path.resolve() == profile_path.absolute(),
                 "combined profile file must not be redirected")
        profile = _read(profile_path)
        expected_hash = matrix["combined_policy_hashes"][candidate_id][model_id]
        _require(profile.get("strategy_hash") == expected_hash,
                 f"combined profile hash differs from matrix for {candidate_id}/{model_id}")
        _require(canonical_profile_hash(profile) == expected_hash,
                 f"combined profile content differs from matrix for {candidate_id}/{model_id}")
        expected_ev = float(matrix["candidate_ev_by_model_chips"][candidate_id][model_id])
        jobs.append((profile_path, candidate_id, model_id, expected_ev, expected_hash))
    return jobs


def _certifier_argv(
    root: Path,
    executable: Path,
    manifest_path: Path,
    profile_path: Path,
    range0: str,
    range1: str,
) -> list[str]:
    """Build a stable root-relative native invocation for certificate bytes."""
    try:
        executable_relative = executable.resolve(strict=True).relative_to(root)
        manifest_relative = manifest_path.resolve(strict=True).relative_to(root)
        profile_relative = profile_path.resolve(strict=True).relative_to(root)
    except ValueError as error:
        raise SolverProfileError(
            "native inputs must be inside the repository root for reproducible certificates"
        ) from error
    return [
        f"./{executable_relative.as_posix()}",
        "--tree-manifest", manifest_relative.as_posix(),
        "--frozen-strategy", profile_relative.as_posix(),
        "--range0", range0,
        "--range1", range1,
        "--max-iterations", "64",
    ]


def certify(
    root: Path,
    artifact_dir: Path,
    native_executable: Path,
    *,
    workers: int = 8,
    tolerance: float = 1e-9,
) -> dict[str, Any]:
    """Certify under an exclusive lock for the stable native staging path."""
    root = root.resolve(strict=True)
    artifact_dir = artifact_dir.resolve(strict=True)
    executable = _validated_certifier(root, native_executable)
    _require(artifact_dir.is_relative_to(root),
             "certified artifact files must be under the repository root")
    with _certification_lock(root):
        return _certify(root, artifact_dir, executable, workers=workers, tolerance=tolerance)


def _certify(
    root: Path,
    artifact_dir: Path,
    native_executable: Path,
    *,
    workers: int = 8,
    tolerance: float = 1e-9,
) -> dict[str, Any]:
    root = root.resolve(strict=True)
    artifact_dir = artifact_dir.resolve(strict=True)
    executable = _validated_certifier(root, native_executable)
    _require(artifact_dir.is_relative_to(root),
             "certified artifact files must be under the repository root")
    matrix_path = next((path for path in (
        artifact_dir / "hybrid-policy-ev-matrix-v4.json",
        artifact_dir / "hybrid-policy-ev-matrix-v3.json",
        artifact_dir / "hybrid-policy-ev-matrix-v1.json",
        artifact_dir / "hybrid-policy-ev-matrix-v2.json",
    ) if path.exists()), None)
    _require(matrix_path is not None, "no hybrid EV matrix report found")
    matrix = _read(matrix_path)
    source_matrix_sha256 = _source_matrix_digest(matrix)
    deltas = _signed_delta_matrix(matrix)
    dominance, equivalence = summarize_candidate_economics(
        matrix["candidate_ev_by_model_chips"], tuple(matrix["model_set"])
    )
    matrix["delta_vs_argmax_chips"] = deltas
    matrix["absolute_delta_vs_argmax_chips"] = deltas
    matrix["delta_semantics"] = (
        "signed candidate root EV minus target_category_argmax root EV, in chips"
    )
    matrix["weak_dominance"] = dominance
    matrix["finite_model_ev_equivalence_classes"] = equivalence
    matrix["report_correction"] = {
        "scope": "signed deltas and all-candidate finite-model dominance/equivalence",
        "root_evs_changed": False,
        "native_certificate_values_changed": False,
        "delta_count": sum(map(len, deltas.values())),
        "dominance_candidate_count": len(matrix["candidate_ev_by_model_chips"]),
    }
    executable_sha256 = _digest(executable)
    manifest_path = (root / "research/strategy_generalization/results/fixed-opponent-plo4-v1/"
                     "plo4-solver-two-raise-1-tree-manifest.json")
    manifest = _read(manifest_path)
    _require(_canonical_digest(manifest) == matrix.get("manifest_hash"),
             "tree manifest identity differs from source EV matrix")
    _require(matrix.get("hero_seat") == 1, "hybrid matrix must identify hero seat 1")
    _require(isinstance(manifest.get("rake"), dict) and manifest["rake"].get("fraction") == 0,
             "two-seat conservation requires a rake-free tree")
    root_pot = manifest.get("pot")
    _require(isinstance(root_pot, (int, float)) and not isinstance(root_pot, bool)
             and math.isfinite(root_pot) and root_pot >= 0, "invalid root pot")
    expected_range_hashes = [hashlib.sha256(value.encode("utf-8")).hexdigest()
                             for value in (
                                 "AsAhQsQh:1,AcAdJcTh:0.5,KhKc9s9c:2,7c7d5h4c:1",
                                 "AcAhKcKh:1,QcQdJdJh:2,9h9d7s7h:1,5c5d4h2c:0.5",
                             )]
    _require(matrix.get("ranges_sha256") == expected_range_hashes,
             "ordered range identities differ from source EV matrix")
    cert_dir = artifact_dir / "native-certificates"
    _require(cert_dir.resolve() == cert_dir, "certificate directory is redirected")
    cert_dir.mkdir(parents=True, exist_ok=True)
    range0 = "AsAhQsQh:1,AcAdJcTh:0.5,KhKc9s9c:2,7c7d5h4c:1"
    range1 = "AcAhKcKh:1,QcQdJdJh:2,9h9d7s7h:1,5c5d4h2c:0.5"
    jobs = _load_profile_jobs(matrix, artifact_dir)
    # Keep the native argv profile path stable when callers choose a different
    # artifact output directory. Verify staged bytes against the source matrix.
    native_input_dir = root / "build/hybrid-certification-inputs-v1"
    _require(native_input_dir.resolve() == native_input_dir,
             "native staging directory escapes or is redirected")
    native_input_dir.mkdir(parents=True, exist_ok=True)
    _require(native_input_dir.resolve() == native_input_dir,
             "native staging directory escapes or is redirected")
    _require(cert_dir.resolve() == cert_dir, "certificate directory is redirected")
    native_jobs = []
    for profile_path, candidate_id, model_id, expected, expected_hash in jobs:
        native_profile = native_input_dir / profile_path.name
        _atomic_write(native_profile, profile_path.read_bytes())
        _require(canonical_profile_hash(_read(native_profile)) == expected_hash,
                 f"staged native profile differs from source matrix for {profile_path.name}")
        native_jobs.append((native_profile, candidate_id, model_id, expected, expected_hash))

    def run(job: tuple[Path, str, str, float, str]) -> tuple[dict[str, Any], bytes]:
        profile_path, candidate_id, model_id, expected, expected_hash = job
        certificate_path = cert_dir / f"hybrid-{candidate_id}__vs__{model_id}.json"
        command = _certifier_argv(root, executable, manifest_path, profile_path, range0, range1)
        _verify_executable(executable, executable_sha256, "before")
        try:
            certificate = _run_json(
                command, timeout=_NATIVE_CERTIFIER_TIMEOUT_SECONDS, label="hybrid certifier",
                cwd=root,
            )
        except SolverProfileError as error:
            raise SolverProfileError(
                f"native certifier execution failed for {profile_path.name}: {error}"
            ) from error
        finally:
            _verify_executable(executable, executable_sha256, "during")
        _require(certificate.get("schema") == "pe-plo4-tree-certification/v1",
                 f"unsupported native certificate schema for {profile_path.name}")
        _require(certificate.get("verdict") == "certified" and
                 certificate.get("converged") is True,
                 f"native certification failed for {profile_path.name}")
        profile = _read(profile_path)
        native_expected_hash = expected_hash
        if not native_expected_hash.startswith("sha256:"):
            native_expected_hash = "sha256:" + native_expected_hash
        scope = certificate.get("exactness_scope")
        _require(certificate.get("mode") == "exact"
                 and certificate.get("guarantee") == "nash"
                 and isinstance(scope, dict)
                 and scope.get("br_mode") == "exact_best_response"
                 and scope.get("all_legal_deviations") is True,
                 f"certificate is not an exact best response over all deviations: "
                 f"{profile_path.name}")
        _require(certificate.get("strategy_hash") == native_expected_hash,
                 f"native policy identity differs for {profile_path.name}")
        _require(certificate.get("tree_hash") == manifest.get("tree_hash"),
                 f"native tree identity differs for {profile_path.name}")
        _require(certificate.get("range_hashes") == [
            entry["hash"] for entry in manifest["ranges"]
        ], f"native ordered-range identity differs for {profile_path.name}")
        seat_values = certificate.get("policy_value", {}).get("chips")
        _require(isinstance(seat_values, list) and len(seat_values) == 2
                 and all(isinstance(value, (int, float)) and not isinstance(value, bool)
                         for value in seat_values),
                 f"native seat values are incomplete for {profile_path.name}")
        opponent_ev, native_ev = map(float, seat_values)
        _require(math.isfinite(opponent_ev) and math.isfinite(native_ev)
                 and math.isclose(opponent_ev + native_ev, root_pot,
                                  rel_tol=0.0, abs_tol=tolerance),
                 f"native seat values do not conserve the root pot for {profile_path.name}")
        _require(math.isfinite(native_ev) and
                 math.isclose(native_ev, expected, rel_tol=0.0, abs_tol=tolerance),
                 f"native/Python EV mismatch for {profile_path.name}")
        contents = (json.dumps(certificate, indent=2, sort_keys=True, allow_nan=False)
                    + "\n").encode("utf-8")
        return {"candidate": candidate_id, "model": model_id,
                "policy_sha256": profile["strategy_hash"],
                "certificate_path": str(certificate_path.relative_to(artifact_dir)),
                "certificate_sha256": hashlib.sha256(contents).hexdigest(),
                "python_ev_chips": expected, "native_ev_chips": native_ev,
                "abs_delta_chips": abs(native_ev - expected),
                "verdict": certificate["verdict"]}, contents

    results = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(run, job) for job in native_jobs]
        try:
            for future in as_completed(futures):
                results.append(future.result())
        except BaseException:
            for future in futures:
                future.cancel()
            raise
    rows = [row for row, _ in results]
    rows.sort(key=lambda row: (row["candidate"], row["model"]))
    expected_count = len(matrix["model_set"]) * 8
    _require(len(rows) == expected_count,
             f"expected {expected_count} native certificates, got {len(rows)}")
    # Publish only after every native invocation and scientific check succeeds.
    ledger = {
        "schema": "pe-hybrid-native-certificate-ledger/v1",
        "native_certificate_count": len(rows),
        "all_certified": all(row["verdict"] == "certified" for row in rows),
        "max_abs_python_vs_native_root_delta_chips": max(
            row["abs_delta_chips"] for row in rows
        ),
        "certificates": rows,
        "source_matrix_sha256": source_matrix_sha256,
        "source_matrix_semantic_sha256": matrix.get("matrix_semantic_sha256"),
        "source_matrix_digest_semantics": (
            "canonical JSON source matrix excluding native_certificates"
        ),
    }
    matrix["native_certificates"] = ledger
    _publish_reports(matrix, matrix_path, [
        (artifact_dir / row["certificate_path"], contents) for row, contents in results
    ])
    return ledger


def _signed_delta_matrix(matrix: dict[str, Any]) -> dict[str, dict[str, float]]:
    candidate_ev = matrix.get("candidate_ev_by_model_chips")
    _require(isinstance(candidate_ev, dict), "candidate EV matrix is required")
    reference = candidate_ev.get("target_category_argmax")
    _require(isinstance(reference, dict), "target_category_argmax reference is required")
    model_set = matrix.get("model_set")
    _require(isinstance(model_set, list) and model_set, "nonempty model_set is required")
    _require(set(reference) == set(model_set), "argmax reference models do not match model_set")
    deltas: dict[str, dict[str, float]] = {}
    for candidate_id, model_values in candidate_ev.items():
        _require(isinstance(model_values, dict), f"candidate {candidate_id} EV map is invalid")
        _require(set(model_values) == set(model_set),
                 f"candidate {candidate_id} models do not match model_set")
        deltas[candidate_id] = {}
        for model_id in model_set:
            ev = float(model_values[model_id])
            baseline = float(reference[model_id])
            delta = ev - baseline
            _require(math.isfinite(ev) and math.isfinite(baseline) and math.isfinite(delta),
                     f"non-finite EV delta for {candidate_id}/{model_id}")
            deltas[candidate_id][model_id] = delta
    return deltas


def regenerate_delta_reports(artifact_dir: Path, *, root: Path | None = None) -> dict[str, Any]:
    """Rebuild reports under the same lock used by native certification."""
    root = (root or Path(__file__).resolve().parents[2]).resolve(strict=True)
    artifact_dir = artifact_dir.resolve(strict=True)
    _require(artifact_dir.is_relative_to(root),
             "certified artifact files must be under the repository root")
    with _certification_lock(root):
        return _regenerate_delta_reports(artifact_dir)


def _regenerate_delta_reports(artifact_dir: Path) -> dict[str, Any]:
    """Repair derived signed-delta outputs without rerunning native certificates."""
    matrix_path = next((path for path in (
        artifact_dir / "hybrid-policy-ev-matrix-v4.json",
        artifact_dir / "hybrid-policy-ev-matrix-v3.json",
        artifact_dir / "hybrid-policy-ev-matrix-v1.json",
        artifact_dir / "hybrid-policy-ev-matrix-v2.json",
    ) if path.exists()), None)
    _require(matrix_path is not None, "no hybrid EV matrix report found")
    matrix = _read(matrix_path)
    deltas = _signed_delta_matrix(matrix)
    dominance, equivalence = summarize_candidate_economics(
        matrix["candidate_ev_by_model_chips"], tuple(matrix["model_set"])
    )
    matrix["delta_vs_argmax_chips"] = deltas
    matrix["absolute_delta_vs_argmax_chips"] = deltas
    matrix["delta_semantics"] = (
        "signed candidate root EV minus target_category_argmax root EV, in chips"
    )
    matrix["weak_dominance"] = dominance
    matrix["finite_model_ev_equivalence_classes"] = equivalence
    matrix["report_correction"] = {
        "scope": "signed deltas and all-candidate finite-model dominance/equivalence",
        "root_evs_changed": False,
        "native_certificate_values_changed": False,
        "delta_count": sum(map(len, deltas.values())),
        "dominance_candidate_count": len(matrix["candidate_ev_by_model_chips"]),
        "legacy_artifact_history": "prior serialized report remains available in git history",
    }
    _publish_reports(matrix, matrix_path, [])
    return {"artifact": matrix_path.name, "candidate_count": len(deltas),
            "model_count": len(matrix["model_set"]),
            "delta_count": sum(map(len, deltas.values())),
            "dominance_relation_count": len(dominance),
            "finite_model_ev_equivalence_class_count": len(equivalence)}


# Published before control rows carried their policy hash. Their CSV bytes are
# kept reproducible; the hashes are in each matrix's source_policy_hashes.
_CSV_WITHOUT_CONTROL_HASHES = frozenset(
    f"hybrid-policy-discovery-{version}{suffix}"
    for version in ("v3", "v4") for suffix in ("", "-registry-v2")
)


def _write_summary_files(matrix: dict[str, Any], artifact_dir: Path) -> None:
    deltas = _signed_delta_matrix(matrix)
    rows_by_pair = {
        (row["candidate"], row["model"]): row
        for row in matrix["native_certificates"]["certificates"]
    }
    csv_policy_hashes = dict(matrix.get("candidate_policy_hashes", {}))
    if matrix.get("artifact_generation") not in _CSV_WITHOUT_CONTROL_HASHES:
        csv_policy_hashes = {**matrix.get("source_policy_hashes", {}), **csv_policy_hashes}
    csv_path = artifact_dir / "hybrid-policy-ev-matrix.csv"
    with _atomic_text_writer(csv_path) as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "candidate", "opponent_model", "root_ev_chips", "delta_vs_argmax_chips",
            "intervention_count", "candidate_policy_sha256", "combined_policy_sha256",
            "native_verdict", "native_certificate_sha256", "native_abs_delta_chips",
        ])
        writer.writeheader()
        for candidate, models in matrix["candidate_ev_by_model_chips"].items():
            for model, ev in models.items():
                cert = rows_by_pair.get((candidate, model), {})
                writer.writerow({
                    "candidate": candidate,
                    "opponent_model": model,
                    "root_ev_chips": format(float(ev), ".17g"),
                    "delta_vs_argmax_chips": format(deltas[candidate][model], ".17g"),
                    "intervention_count": matrix.get("intervention_count", {}).get(candidate, 0),
                    "candidate_policy_sha256": csv_policy_hashes.get(candidate, ""),
                    "combined_policy_sha256": matrix.get("combined_policy_hashes", {}).get(
                        candidate, {}
                    ).get(model, ""),
                    "native_verdict": cert.get("verdict", "existing-control-only"),
                    "native_certificate_sha256": cert.get("certificate_sha256", ""),
                    "native_abs_delta_chips": format(float(cert.get("abs_delta_chips", 0.0)), ".17g"),
                })
    attribution_path = artifact_dir / "hybrid-policy-intervention-attribution.csv"
    with _atomic_text_writer(attribution_path) as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "candidate", "opponent_model", "intervention", "node",
            "hero_combo_index", "hero_hand", "reach_probability", "zero_reach",
            "marginal_root_ev_delta_chips", "marginal_delta_semantics",
        ])
        writer.writeheader()
        for candidate, details in matrix.get("intervention_provenance", {}).items():
            for model, model_record in details.get("attribution_by_model", {}).items():
                for intervention, row in model_record.get("interventions", {}).items():
                    writer.writerow({
                        "candidate": candidate,
                        "opponent_model": model,
                        "intervention": intervention,
                        "node": row["intervention_node"],
                        "hero_combo_index": row["ordered_hero_combo_index"],
                        "hero_hand": row["hero_hand"],
                        "reach_probability": format(row["reach_probability"], ".17g"),
                        "zero_reach": str(row["zero_reach"]).lower(),
                        "marginal_root_ev_delta_chips": format(
                            row["marginal_root_ev_delta_chips"], ".17g"
                        ),
                        "marginal_delta_semantics": row["marginal_delta_semantics"],
                    })
    lines = [
        "# Hybrid policy EV matrix",
        "",
        f"Schema: `{matrix['schema']}`; evaluation: `{matrix['evaluation_kind']}`.",
        "",
        "All values are chips per hand under the fixture's ordered weighted ranges.",
        "This is a retrospective in-sample finite-model experiment.",
        "",
        "| Candidate | Interventions | " + " | ".join(matrix["model_set"]) + " |",
        "|---|---:|" + "---:|" * len(matrix["model_set"]),
    ]
    for candidate, model_values in matrix["candidate_ev_by_model_chips"].items():
        count = matrix.get("intervention_count", {}).get(candidate, 0)
        cells = " | ".join(format(float(model_values[model]), ".12g")
                           for model in matrix["model_set"])
        lines.append(f"| {candidate} | {count} | {cells} |")
    lines.extend(["", "## Weak dominance", ""])
    dominance = matrix.get("weak_dominance", [])
    if dominance:
        for row in dominance:
            lines.append(f"- `{row['dominant']}` weakly dominates `{row['dominated']}`; "
                         f"strict on {', '.join(row['strict_models']) or 'none'}.")
    else:
        lines.append("No weak-dominance relation was detected.")
    lines.extend(["", "## Signed EV delta vs target category argmax", "",
                  "Delta is candidate root EV minus target category argmax root EV, in chips.",
                  "Negative values indicate lower EV than the reference.", "",
                  "| Candidate | " + " | ".join(matrix["model_set"]) + " |",
                  "|---|" + "---:|" * len(matrix["model_set"])])
    for candidate in matrix["candidate_ev_by_model_chips"]:
        cells = " | ".join(format(deltas[candidate][model], ".12g")
                           for model in matrix["model_set"])
        lines.append(f"| {candidate} | {cells} |")
    lines.extend(["", "## Intervention reach and marginal EV attribution", "",
                  ("Reach is the compatible-joint-prior probability of reaching the "
                   "declared hero combo at the intervention node under the complete "
                   "candidate policy and opponent model. Each marginal delta compares "
                   "the candidate with that one intervention reverted while holding "
                   "other intervention cells fixed. These deltas are not additive when "
                   "interventions interact."), "",
                  ("| Candidate | Opponent | Intervention | Node | Hero combo | Reach | "
                   "Zero reach | Marginal EV delta (chips) |"),
                  "|---|---|---|---:|---|---:|---|---:|"])
    for candidate, details in matrix.get("intervention_provenance", {}).items():
        for model, model_record in details.get("attribution_by_model", {}).items():
            for intervention, row in model_record.get("interventions", {}).items():
                lines.append(
                    f"| {html.escape(candidate)} | {html.escape(model)} | "
                    f"{html.escape(intervention)} | {row['intervention_node']} | "
                    f"{html.escape(row['hero_hand'])} | "
                    f"{row['reach_probability']:.12g} | "
                    f"{str(row['zero_reach']).lower()} | "
                    f"{row['marginal_root_ev_delta_chips']:.12g} |"
                )
    lines.extend([
        "", "## Native verification", "",
        (f"Certified pairs: {matrix['native_certificates']['native_certificate_count']}; "
         + "maximum absolute native/Python EV difference: "
         + f"{matrix['native_certificates']['max_abs_python_vs_native_root_delta_chips']:.17g} chips."),
        "", "Interaction terms and full policy identities are recorded in the JSON report.",
    ])
    _atomic_write(artifact_dir / "hybrid-policy-ev-matrix.md",
                  ("\n".join(lines) + "\n").encode("utf-8"))
    _write_delta_svg(matrix, deltas, artifact_dir / "hybrid-policy-ev-delta.svg")


def _write_delta_svg(matrix: dict[str, Any], deltas: dict[str, dict[str, float]],
                     path: Path) -> None:
    candidates = list(matrix["candidate_ev_by_model_chips"])
    models = list(matrix["model_set"])
    cell_w, cell_h, left, top = 118, 30, 210, 74
    width = left + cell_w * len(models) + 24
    height = top + cell_h * len(candidates) + 48
    limit = max((abs(value) for values in deltas.values() for value in values.values()),
                default=1.0) or 1.0
    parts = [(f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
              f'viewBox="0 0 {width} {height}" role="img" '
              'aria-labelledby="title desc">'),
             '<title id="title">Signed hybrid EV deltas</title>',
             '<desc id="desc">Candidate root EV minus target category argmax root EV, in chips.</desc>',
             '<rect width="100%" height="100%" fill="#ffffff"/>',
             ('<text x="12" y="26" font-size="16" font-family="sans-serif">'
              'Signed EV delta vs target category argmax (chips)</text>')]
    for j, model in enumerate(models):
        x = left + j * cell_w + 4
        parts.append(f'<text x="{x}" y="{top - 10}" font-size="9" '
                     f'font-family="sans-serif" transform="rotate(-35 {x} {top - 10})">'
                     f'{html.escape(model)}</text>')
    for i, candidate in enumerate(candidates):
        y = top + i * cell_h
        parts.append(f'<text x="{left - 8}" y="{y + 20}" font-size="11" '
                     f'font-family="sans-serif" text-anchor="end">{html.escape(candidate)}</text>')
        for j, model in enumerate(models):
            value = deltas[candidate][model]
            intensity = min(1.0, abs(value) / limit)
            channel = round(245 - 150 * intensity)
            if value >= 0:
                fill = f"rgb({channel},{channel},245)"
            else:
                fill = f"rgb(245,{channel},{channel})"
            x = left + j * cell_w
            parts.append(f'<rect x="{x}" y="{y}" width="{cell_w}" height="{cell_h}" '
                         f'fill="{fill}" stroke="#ffffff"/>')
            parts.append(f'<text x="{x + cell_w / 2:g}" y="{y + 20}" font-size="9" '
                         f'font-family="sans-serif" text-anchor="middle">{value:.6g}</text>')
    parts.append("</svg>")
    _atomic_write(path, ("\n".join(parts) + "\n").encode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument("--native-executable", type=Path)
    parser.add_argument("--report-only", action="store_true",
                        help="recompute derived delta reports from existing EVs and certificates")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if args.report_only:
        result = regenerate_delta_reports(args.artifact_dir, root=args.root)
    else:
        if args.native_executable is None:
            parser.error("--native-executable is required unless --report-only is set")
        result = certify(args.root, args.artifact_dir, args.native_executable,
                         workers=args.workers)
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
