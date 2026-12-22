"""Generate and verify native certificates for the hybrid EV matrix."""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import math
import os
import subprocess  # nosec B404: a validated local native certifier is required for verification.
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from hybrid_policy_discovery import summarize_candidate_economics
from solver_profiles import _require


def _read(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    _require(isinstance(value, dict), f"expected JSON object in {path}")
    return value


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def certify(
    root: Path,
    artifact_dir: Path,
    native_executable: Path,
    *,
    workers: int = 8,
    tolerance: float = 1e-9,
) -> dict[str, Any]:
    matrix_path = next((path for path in (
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
    }
    executable = native_executable.resolve(strict=True)
    allowed_roots = ((root / "build").resolve(), (root / "build-economic").resolve())
    _require(
        executable.name == "pe-plo4-certify"
        and any(executable.is_relative_to(path) for path in allowed_roots)
        and executable.is_file()
        and os.access(executable, os.X_OK),
        "native certifier must be the built pe-plo4-certify under the repository build directory",
    )
    manifest_path = (root / "research/strategy_generalization/results/fixed-opponent-plo4-v1/"
                     "plo4-solver-two-raise-1-tree-manifest.json")
    cert_dir = artifact_dir / "native-certificates"
    cert_dir.mkdir(parents=True, exist_ok=True)
    range0 = "AsAhQsQh:1,AcAdJcTh:0.5,KhKc9s9c:2,7c7d5h4c:1"
    range1 = "AcAhKcKh:1,QcQdJdJh:2,9h9d7s7h:1,5c5d4h2c:0.5"
    jobs = []
    for profile_path in sorted((artifact_dir / "combined-profiles").glob("*.json")):
        stem = profile_path.stem.removeprefix("hybrid-")
        candidate_id, model_id = stem.split("__vs__", 1)
        expected = float(matrix["candidate_ev_by_model_chips"][candidate_id][model_id])
        certificate_path = cert_dir / f"{stem}.json"
        jobs.append((profile_path, certificate_path, candidate_id, model_id, expected))

    def run(job: tuple[Path, Path, str, str, float]) -> dict[str, Any]:
        profile_path, certificate_path, candidate_id, model_id, expected = job
        completed = subprocess.run(  # nosec B603: static argv; executable is validated under the build root.
            ["./pe-plo4-certify", "--tree-manifest", str(manifest_path),
             "--frozen-strategy", str(profile_path), "--range0", range0,
             "--range1", range1, "--max-iterations", "64"],
            cwd=executable.parent, check=True, capture_output=True, text=True,
        )
        certificate = json.loads(completed.stdout)
        _require(certificate.get("schema") == "pe-plo4-tree-certification/v1",
                 f"unsupported native certificate schema for {profile_path.name}")
        _require(certificate.get("verdict") == "certified" and
                 certificate.get("converged") is True,
                 f"native certification failed for {profile_path.name}")
        profile = _read(profile_path)
        expected_hash = profile["strategy_hash"]
        if not str(expected_hash).startswith("sha256:"):
            expected_hash = "sha256:" + str(expected_hash)
        _require(certificate.get("strategy_hash") == expected_hash,
                 f"native policy identity differs for {profile_path.name}")
        native_ev = float(certificate["policy_value"]["chips"][1])
        _require(math.isfinite(native_ev) and
                 math.isclose(native_ev, expected, rel_tol=0.0, abs_tol=tolerance),
                 f"native/Python EV mismatch for {profile_path.name}")
        certificate_path.write_text(
            json.dumps(certificate, indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        return {"candidate": candidate_id, "model": model_id,
                "policy_sha256": profile["strategy_hash"],
                "certificate_path": str(certificate_path.relative_to(artifact_dir)),
                "certificate_sha256": _digest(certificate_path),
                "python_ev_chips": expected, "native_ev_chips": native_ev,
                "abs_delta_chips": abs(native_ev - expected),
                "verdict": certificate["verdict"]}

    rows = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(run, job) for job in jobs]
        for future in as_completed(futures):
            rows.append(future.result())
    rows.sort(key=lambda row: (row["candidate"], row["model"]))
    expected_count = len(matrix["model_set"]) * 8
    _require(len(rows) == expected_count,
             f"expected {expected_count} native certificates, got {len(rows)}")
    ledger = {
        "schema": "pe-hybrid-native-certificate-ledger/v1",
        "native_certificate_count": len(rows),
        "all_certified": all(row["verdict"] == "certified" for row in rows),
        "max_abs_python_vs_native_root_delta_chips": max(
            row["abs_delta_chips"] for row in rows
        ),
        "certificates": rows,
        "source_matrix_sha256": _digest(matrix_path),
        "source_matrix_semantic_sha256": matrix.get("matrix_semantic_sha256"),
    }
    matrix["native_certificates"] = ledger
    matrix_path.write_text(json.dumps(matrix, indent=2, sort_keys=True,
                                      allow_nan=False) + "\n", encoding="utf-8")
    _write_summary_files(matrix, artifact_dir)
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


def regenerate_delta_reports(artifact_dir: Path) -> dict[str, Any]:
    """Repair derived signed-delta outputs without rerunning native certificates."""
    matrix_path = next((path for path in (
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
    matrix_path.write_text(json.dumps(matrix, indent=2, sort_keys=True,
                                      allow_nan=False) + "\n", encoding="utf-8")
    _write_summary_files(matrix, artifact_dir)
    return {"artifact": matrix_path.name, "candidate_count": len(deltas),
            "model_count": len(matrix["model_set"]),
            "delta_count": sum(map(len, deltas.values())),
            "dominance_relation_count": len(dominance),
            "finite_model_ev_equivalence_class_count": len(equivalence)}


def _write_summary_files(matrix: dict[str, Any], artifact_dir: Path) -> None:
    deltas = _signed_delta_matrix(matrix)
    rows_by_pair = {
        (row["candidate"], row["model"]): row
        for row in matrix["native_certificates"]["certificates"]
    }
    csv_path = artifact_dir / "hybrid-policy-ev-matrix.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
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
                    "candidate_policy_sha256": matrix.get("candidate_policy_hashes", {}).get(candidate, ""),
                    "combined_policy_sha256": matrix.get("combined_policy_hashes", {}).get(
                        candidate, {}
                    ).get(model, ""),
                    "native_verdict": cert.get("verdict", "existing-control-only"),
                    "native_certificate_sha256": cert.get("certificate_sha256", ""),
                    "native_abs_delta_chips": format(float(cert.get("abs_delta_chips", 0.0)), ".17g"),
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
    lines.extend([
        "", "## Native verification", "",
        (f"Certified pairs: {matrix['native_certificates']['native_certificate_count']}; "
         + "maximum absolute native/Python EV difference: "
         + f"{matrix['native_certificates']['max_abs_python_vs_native_root_delta_chips']:.17g} chips."),
        "", "Interaction terms and full policy identities are recorded in the JSON report.",
    ])
    (artifact_dir / "hybrid-policy-ev-matrix.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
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
    path.write_text("\n".join(parts) + "\n", encoding="utf-8")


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
        result = regenerate_delta_reports(args.artifact_dir)
    else:
        if args.native_executable is None:
            parser.error("--native-executable is required unless --report-only is set")
        result = certify(args.root, args.artifact_dir, args.native_executable,
                         workers=args.workers)
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
