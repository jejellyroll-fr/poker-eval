"""Run exact native references for the frozen v2 development split only."""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "research/strategy_generalization/fixtures/prospective-economic-heldout-v2.json"
PARENT_PROTOCOL = ROOT / "research/strategy_generalization/results/prospective-economic-protocol-v2.json"
PROTOCOL = ROOT / "research/strategy_generalization/results/prospective-economic-v2-reference-generation-r1.json"
OUTPUT_DIR = ROOT / "research/strategy_generalization/results/prospective-economic-v2-reference-r1"
REPORT = ROOT / "research/strategy_generalization/results/prospective-economic-v2-reference-run-r1.json"
DEFAULT_NATIVE_LANE = ROOT / "build-economic/tools/pe-plo4-lane-a"

FROZEN_FIXTURE_SHA256 = "aca81cfeedf993c84d5579a0e22b055d74c63264cc82d2a3c7cb45d14313097f"
FROZEN_PARENT_PROTOCOL_SHA256 = "ccfb7f392ed533233a932cceacd266c08999a61ffce2ef280300889ee704dce5"
FROZEN_NATIVE_LANE_SHA256 = "d02c3cb44fe94d6906456d9559bbd2b020403df1ac46428837bbed77f5da6ba8"
GENERATION_ID = "prospective-economic-v2-development-reference-r1"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _board_text(value: str) -> str:
    return value


def _read_frozen_generation() -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, str]]:
    fixture_bytes = FIXTURE.read_bytes()
    parent_protocol_bytes = PARENT_PROTOCOL.read_bytes()
    protocol_bytes = PROTOCOL.read_bytes()
    fixture_hash = hashlib.sha256(fixture_bytes).hexdigest()
    parent_protocol_hash = hashlib.sha256(parent_protocol_bytes).hexdigest()
    protocol_hash = hashlib.sha256(protocol_bytes).hexdigest()
    runner_hash = sha256(Path(__file__).resolve())
    fixture = json.loads(fixture_bytes)
    protocol = json.loads(protocol_bytes)
    generation = protocol.get("reference_generation", {})

    if fixture_hash != FROZEN_FIXTURE_SHA256 or generation.get("fixture_sha256") != fixture_hash:
        raise ValueError("fixture bytes do not match the frozen reference generation")
    if parent_protocol_hash != FROZEN_PARENT_PROTOCOL_SHA256:
        raise ValueError("parent protocol bytes differ from the frozen v2 preregistration")
    if protocol.get("execution_status") != "NOT EXECUTED":
        raise ValueError("economic protocol must remain unexecuted before candidate evaluation")
    if generation.get("schema") != "pe-555-economic-native-reference-generation/v1":
        raise ValueError("unsupported native reference-generation schema")
    if generation.get("generation_id") != GENERATION_ID:
        raise ValueError("unexpected native reference-generation identity")
    if generation.get("status") != "FROZEN_BEFORE_REFERENCE_RUN":
        raise ValueError("native reference generation was not frozen before execution")
    if generation.get("parent_protocol_sha256") != parent_protocol_hash:
        raise ValueError("new generation is not bound to the exact parent protocol")
    if generation.get("runner_source_sha256") != runner_hash:
        raise ValueError("runner source bytes differ from the frozen reference generation")
    if generation.get("native_lane_binary_sha256") != FROZEN_NATIVE_LANE_SHA256:
        raise ValueError("protocol does not declare the required native executable identity")
    if generation.get("validation_or_final_contexts_permitted") is not False:
        raise ValueError("reference generation must prohibit validation and final-test contexts")
    if generation.get("candidate_economic_ev_permitted") is not False:
        raise ValueError("reference generation must prohibit candidate economic evaluation")

    development = [context for context in fixture["contexts"]
                   if context.get("split") == "development"]
    context_ids = [context["context_id"] for context in development]
    if len(development) != 4 or context_ids != generation.get("development_context_ids"):
        raise ValueError("development contexts differ from the frozen reference generation")

    return protocol, development, {
        "fixture_sha256": fixture_hash,
        "parent_protocol_sha256": parent_protocol_hash,
        "protocol_sha256": protocol_hash,
        "runner_source_sha256": runner_hash,
    }


def _verified_inputs(binary: Path | None) -> tuple[list[dict[str, Any]], bytes, dict[str, str]]:
    _, development, identities = _read_frozen_generation()
    lane = (binary or DEFAULT_NATIVE_LANE).expanduser().resolve()
    if not lane.is_file():
        raise FileNotFoundError(f"native solver binary not found: {lane}")
    lane_bytes = lane.read_bytes()
    lane_hash = hashlib.sha256(lane_bytes).hexdigest()
    if lane_hash != FROZEN_NATIVE_LANE_SHA256:
        raise ValueError("caller-provided native executable does not match the frozen SHA-256")
    identities["native_lane_binary_sha256"] = lane_hash
    return development, lane_bytes, identities


def run_development_references(binary: Path | None = None) -> dict[str, Any]:
    development, lane_bytes, identities = _verified_inputs(binary)
    if OUTPUT_DIR.exists() and any(OUTPUT_DIR.iterdir()):
        raise FileExistsError(
            f"reference output directory is not empty: {OUTPUT_DIR}; "
            "use a clean checkout or move the prior generation"
        )
    if REPORT.exists():
        raise FileExistsError(f"reference run report already exists: {REPORT}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    protocol = json.loads(PROTOCOL.read_text(encoding="utf-8"))
    context_manifest = {row["context_id"]: row for row in protocol["context_manifest"]}
    with tempfile.TemporaryDirectory(prefix="pe-v2-native-reference-") as temporary:
        lane = Path(temporary) / "pe-plo4-lane-a"
        lane.write_bytes(lane_bytes)
        lane.chmod(0o700)
        if sha256(lane) != FROZEN_NATIVE_LANE_SHA256:
            raise ValueError("verified native executable copy changed before launch")
        for context in development:
            prefix = OUTPUT_DIR / context["context_id"]
            manifest_path = prefix.with_suffix(".tree.json")
            profile_path = prefix.with_suffix(".profile.json")
            report_path = prefix.with_suffix(".solver.json")
            invested = context["invested"]
            if len(invested) != 2 or invested[0] != invested[1]:
                raise ValueError(
                    f"native CLI accepts one invested amount; context {context['context_id']} "
                    "must have equal investments for both seats"
                )
            command = [
                str(lane),
                "--board", _board_text(context["board"]),
                "--range0", context["range0"],
                "--range1", context["range1"],
                "--pot", str(context["pot"]),
                "--stack", str(context["stack"]),
                "--invested", str(invested[0]),
                "--big-blind", str(context["big_blind"]),
                "--min-raise", str(context["min_raise"]),
                "--first-to-act", str(context["first_to_act"]),
                "--bet-fractions", ",".join(map(str, context["bet_fractions"])),
                "--raise-fractions", "none",
                "--iterations", str(context["solver"]["iterations"]),
                "--exploitability-interval", str(context["solver"]["exploitability_interval"]),
                "--seed", str(context["seed"]),
                "--algorithm", context["solver"]["algorithm"],
                "--tree-manifest", str(manifest_path),
                "--frozen-strategy", str(profile_path),
                "--output", str(report_path),
            ]
            # Every argument besides the verified executable comes from fixture bytes
            # whose SHA is frozen in the generation protocol. No shell is involved.
            completed = subprocess.run(
                command, capture_output=True, text=True, check=False, shell=False
            )
            if completed.returncode != 0:
                raise RuntimeError(
                    f"native development reference failed for {context['context_id']}: "
                    f"{completed.stderr.strip()}"
                )
            if not all(path.is_file() for path in (manifest_path, profile_path, report_path)):
                raise RuntimeError(f"native outputs incomplete for {context['context_id']}")
            native_report = json.loads(report_path.read_text(encoding="utf-8"))
            recorded_command = list(command)
            recorded_command[0] = "<verified-native-lane>"
            for option, path in (
                ("--tree-manifest", manifest_path),
                ("--frozen-strategy", profile_path),
                ("--output", report_path),
            ):
                recorded_command[recorded_command.index(option) + 1] = "<output>/" + path.name
            records.append({
                "context_id": context["context_id"],
                "split": "development",
                "coverage_expectation": context["coverage_expectation"],
                "board": context["board"],
                "range_spec_sha256": context_manifest[context["context_id"]]["range_spec_sha256"],
                "tree_manifest_sha256": sha256(manifest_path),
                "frozen_profile_sha256": sha256(profile_path),
                "solver_report_sha256": sha256(report_path),
                "solver_progress": native_report.get("progress"),
                "nash_conv_chips": native_report.get("metrics", {}).get("nash_conv"),
                "exploitability_chips": native_report.get("metrics", {}).get("exploitability_chips"),
                "br_gap_chips_by_seat": native_report.get("metrics", {}).get("br_gap"),
                "br_mode": native_report.get("metrics", {}).get("br_mode"),
                "solver_guarantee": native_report.get("metrics", {}).get("guarantee"),
                "command": recorded_command,
            })

    result = {
        "schema": "pe-555-economic-native-reference-run/v1",
        "generation_id": GENERATION_ID,
        **identities,
        "development_context_count": len(records),
        "validation_or_final_test_executed": False,
        "candidate_economic_ev_computed": False,
        "candidate_or_mixture_selection_performed": False,
        "execution_scope": "development-only native solver reference generation; no candidate EVs",
        "contexts": records,
    }
    REPORT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    run_development_references()
