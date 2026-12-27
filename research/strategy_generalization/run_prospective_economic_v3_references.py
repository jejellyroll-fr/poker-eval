"""Generate native solver references for v3 development contexts only."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "research/strategy_generalization/fixtures/prospective-economic-factorial-v3.json"
PROTOCOL = ROOT / "research/strategy_generalization/results/prospective-economic-factorial-protocol-v3.json"
OUTPUT_DIR = ROOT / "research/strategy_generalization/results/prospective-economic-factorial-v3-native-v4"
RUN_MANIFEST = ROOT / "research/strategy_generalization/results/prospective-economic-factorial-v3-native-manifest-v4.json"
LANE = ROOT / "build-economic/tools/pe-plo4-lane-a"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def generate_development_references(
    output_dir: Path = OUTPUT_DIR,
    run_manifest_path: Path = RUN_MANIFEST,
) -> dict[str, Any]:
    output_dir = output_dir.resolve()
    run_manifest_path = run_manifest_path.resolve()
    fixture_bytes = FIXTURE.read_bytes()
    protocol_bytes = PROTOCOL.read_bytes()
    fixture_hash = hashlib.sha256(fixture_bytes).hexdigest()
    protocol = json.loads(protocol_bytes)
    fixture = json.loads(fixture_bytes)
    solver_config = protocol["native_solver_reference"]
    if protocol.get("schema") != "pe-555-prospective-economic-factorial-protocol/v3":
        raise ValueError("unsupported v3 factorial protocol schema")
    if protocol.get("execution_status") != "NOT EXECUTED":
        raise ValueError("candidate protocol must remain unexecuted before reference generation")
    if fixture_hash != protocol.get("fixture_sha256"):
        raise ValueError("fixture hash does not match the v3 protocol")
    if sha256(Path(__file__)) != solver_config.get("runner_source_sha256"):
        raise ValueError("native reference runner differs from the frozen source hash")
    if not LANE.is_file() or sha256(LANE) != solver_config.get("native_lane_binary_sha256"):
        raise ValueError("native lane binary differs from the frozen binary identity")
    if not output_dir.resolve().is_relative_to(ROOT):
        raise ValueError("native reference outputs must remain inside the repository")
    if not run_manifest_path.resolve().is_relative_to(ROOT):
        raise ValueError("native run manifest must remain inside the repository")
    if output_dir.exists() and any(output_dir.iterdir()):
        raise FileExistsError(f"refusing to overwrite native reference outputs: {output_dir}")
    if run_manifest_path.exists():
        raise FileExistsError(f"refusing to overwrite native run manifest: {run_manifest_path}")

    development = [context for context in fixture["contexts"]
                   if context.get("split") == "development"]
    if len(development) != solver_config["development_context_count"]:
        raise ValueError("development context count differs from the frozen solver plan")
    output_dir.mkdir(parents=True, exist_ok=True)
    artifacts: dict[str, dict[str, Any]] = {}
    for context in development:
        if context["invested"][0] != context["invested"][1]:
            raise ValueError("native lane currently accepts equal seat investments only")
        context_id = context["context_id"]
        prefix = output_dir / context_id
        manifest_path = prefix.with_suffix(".tree.json")
        profile_path = prefix.with_suffix(".profile.json")
        report_path = prefix.with_suffix(".solver.json")
        command = [
            str(LANE),
            "--board", context["board"],
            "--range0", context["range0"],
            "--range1", context["range1"],
            "--pot", str(context["pot"]),
            "--stack", str(context["stack"]),
            "--invested", str(context["invested"][0]),
            "--big-blind", str(context["big_blind"]),
            "--min-raise", str(context["min_raise"]),
            "--first-to-act", str(context["first_to_act"]),
            "--bet-fractions", ",".join(map(str, context["bet_fractions"])),
            "--raise-fractions", "none",
            "--iterations", str(solver_config["iterations"]),
            "--exploitability-interval", str(solver_config["exploitability_interval"]),
            "--seed", str(context["seed"]),
            "--algorithm", solver_config["algorithm"],
            "--tree-manifest", str(manifest_path),
            "--frozen-strategy", str(profile_path),
            "--output", str(report_path),
        ]
        completed = subprocess.run(
            command, capture_output=True, text=True, check=False, shell=False
        )
        if completed.returncode != 0:
            raise RuntimeError(f"native solver failed for {context_id}: {completed.stderr.strip()}")
        if not all(path.is_file() for path in (manifest_path, profile_path, report_path)):
            raise RuntimeError(f"native outputs are incomplete for {context_id}")
        report = json.loads(report_path.read_text(encoding="utf-8"))
        _require_report_progress(report, solver_config["iterations"])
        artifacts[context_id] = {
            "split": context["split"],
            "manifest_path": str(manifest_path.relative_to(ROOT)),
            "target_profile_path": str(profile_path.relative_to(ROOT)),
            "solver_report_path": str(report_path.relative_to(ROOT)),
            "manifest_sha256": sha256(manifest_path),
            "target_profile_sha256": sha256(profile_path),
            "solver_report_sha256": sha256(report_path),
            "ranges": [context["range0"], context["range1"]],
            "root_action_ids": [edge["id"] for edge in
                                json.loads(manifest_path.read_text())["nodes"][0]["actions"]],
            "progress": report["progress"],
            "nashconv_chips": report["metrics"]["nash_conv"],
            "exploitability_chips": report["metrics"]["exploitability_chips"],
        }

    result = {
        "schema": "pe-555-prospective-economic-factorial-v3-native-manifest/v1",
        "protocol_before_native_references_sha256": hashlib.sha256(protocol_bytes).hexdigest(),
        "fixture_sha256": fixture_hash,
        "runner_source_sha256": sha256(Path(__file__)),
        "native_lane_binary_sha256": sha256(LANE),
        "validation_or_final_test_executed": False,
        "candidate_or_mixture_selection_performed": False,
        "development_context_count": len(artifacts),
        "contexts": artifacts,
    }
    run_manifest_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n",
                                 encoding="utf-8")
    return result


def _require_report_progress(report: dict[str, Any], iterations: int) -> None:
    progress = report.get("progress", {})
    if progress.get("iteration") != iterations or progress.get("complete") is not True:
        raise RuntimeError("native reference did not complete the frozen iteration budget")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    parser.add_argument("--run-manifest", type=Path, default=RUN_MANIFEST)
    options = parser.parse_args()
    generate_development_references(options.output_dir, options.run_manifest)
