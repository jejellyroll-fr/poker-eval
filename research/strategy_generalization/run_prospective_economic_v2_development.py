"""Run frozen native solver references on development contexts only."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess  # nosec B404
import tempfile
from pathlib import Path
from typing import Any

# The native executable is copied to a private directory and hash-verified.
ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "research/strategy_generalization/fixtures/prospective-economic-heldout-v2.json"
PROTOCOL = ROOT / "research/strategy_generalization/results/prospective-economic-protocol-v2.json"
REFERENCE_GENERATION = ROOT / "research/strategy_generalization/results/prospective-economic-v2-reference-generation-r1.json"
OUTPUT_DIR = ROOT / "research/strategy_generalization/results/prospective-economic-v2-development"
REPORT = ROOT / "research/strategy_generalization/results/prospective-economic-development-run-v2.json"
FROZEN_FIXTURE_SHA256 = "aca81cfeedf993c84d5579a0e22b055d74c63264cc82d2a3c7cb45d14313097f"
FROZEN_PROTOCOL_SHA256 = "ccfb7f392ed533233a932cceacd266c08999a61ffce2ef280300889ee704dce5"
FROZEN_REFERENCE_GENERATION_SHA256 = "8f856ac7cb9650c0be8c0a7d212cb6bac856db74fb48d681f3ca9ea63f849db7"
FROZEN_NATIVE_LANE_SHA256 = "d02c3cb44fe94d6906456d9559bbd2b020403df1ac46428837bbed77f5da6ba8"
NATIVE_OPTIONS = (
    "--board", "--range0", "--range1", "--pot", "--stack", "--invested",
    "--big-blind", "--min-raise", "--first-to-act", "--bet-fractions",
    "--raise-fractions", "--iterations", "--exploitability-interval", "--seed",
    "--algorithm", "--tree-manifest", "--frozen-strategy", "--output",
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _board_text(value: str) -> str:
    return value


def _run_verified(command: list[str], executable_bytes: bytes) -> subprocess.CompletedProcess[str]:
    """Launch only the pinned executable bytes from a private temporary directory."""
    if (len(command) != 1 + 2 * len(NATIVE_OPTIONS)
            or tuple(command[1::2]) != NATIVE_OPTIONS
            or any(not isinstance(value, str) or "\0" in value for value in command)):
        raise ValueError("native arguments do not match the fixed development invocation")
    if any(not value or value.startswith("-") for value in command[2::2]):
        raise ValueError("native argument values must be nonempty and cannot be options")
    for path in command[-5::2]:
        if not Path(path).is_absolute() or Path(path).resolve().parent != OUTPUT_DIR.resolve():
            raise ValueError("native output path must be inside the development output directory")
    if hashlib.sha256(executable_bytes).hexdigest() != FROZEN_NATIVE_LANE_SHA256:
        raise ValueError("native solver binary differs from the frozen reference-generation SHA-256")
    with tempfile.TemporaryDirectory(prefix="pe-v2-development-lane-") as temporary:
        executable = Path(temporary) / "pe-plo4-lane-a"
        executable.write_bytes(executable_bytes)
        executable.chmod(0o700)
        if sha256(executable) != FROZEN_NATIVE_LANE_SHA256:
            raise ValueError("verified native executable copy changed before launch")
        # Both the executable and argv[0] identify the verified private copy.
        # The caller-provided path is never passed to the process launcher.
        # The private executable is hash-verified before and after launch.
        completed = subprocess.run(  # nosec B603
            ["./pe-plo4-lane-a", *command[1:]],
            cwd=temporary, env={"LANG": "C", "LC_ALL": "C"}, timeout=86400,
            capture_output=True, text=True, check=False, shell=False,
        )
        if sha256(executable) != FROZEN_NATIVE_LANE_SHA256:
            raise ValueError("verified native executable copy changed during launch")
        return completed


def run_development(binary: Path | None = None) -> dict[str, Any]:
    lane = binary or ROOT / "build-economic/tools/pe-plo4-lane-a"
    fixture_bytes = FIXTURE.read_bytes()
    fixture = json.loads(fixture_bytes)
    protocol_bytes = PROTOCOL.read_bytes()
    protocol = json.loads(protocol_bytes)
    fixture_hash = hashlib.sha256(fixture_bytes).hexdigest()
    protocol_hash = hashlib.sha256(protocol_bytes).hexdigest()
    if protocol["schema"] != "pe-555-prospective-economic-protocol/v2":
        raise ValueError("only the frozen prospective-economic-v2 protocol is supported")
    if fixture_hash != FROZEN_FIXTURE_SHA256 or fixture_hash != protocol["fixture_sha256"]:
        raise ValueError("fixture hash does not match the frozen protocol")
    if protocol_hash != FROZEN_PROTOCOL_SHA256:
        raise ValueError("protocol bytes differ from the frozen v2 preregistration")
    if protocol.get("execution_status") != "NOT EXECUTED":
        raise ValueError("protocol must be unexecuted before development run")
    reference_generation_bytes = REFERENCE_GENERATION.read_bytes()
    reference_generation_hash = hashlib.sha256(reference_generation_bytes).hexdigest()
    if reference_generation_hash != FROZEN_REFERENCE_GENERATION_SHA256:
        raise ValueError("reference-generation bytes differ from the frozen v2 generation")
    reference_generation_document = json.loads(reference_generation_bytes)
    generation = reference_generation_document.get("reference_generation")
    if (reference_generation_document.get("schema") !=
            "pe-555-prospective-economic-protocol/v2" or not isinstance(generation, dict)):
        raise ValueError("unsupported v2 native reference-generation document")
    if generation.get("schema") != "pe-555-economic-native-reference-generation/v1":
        raise ValueError("unsupported native reference-generation schema")
    if generation.get("status") != "FROZEN_BEFORE_REFERENCE_RUN":
        raise ValueError("native reference generation was not frozen before execution")
    if generation.get("parent_protocol_sha256") != protocol_hash:
        raise ValueError("reference generation is not bound to the frozen v2 protocol")
    if generation.get("fixture_sha256") != fixture_hash:
        raise ValueError("reference generation is not bound to the frozen v2 fixture")
    expected_lane_hash = generation.get("native_lane_binary_sha256")
    if expected_lane_hash != FROZEN_NATIVE_LANE_SHA256:
        raise ValueError("reference generation does not declare the frozen native lane identity")
    if not lane.is_file():
        raise FileNotFoundError(f"native solver binary not found: {lane}")
    lane_bytes = lane.read_bytes()
    binary_hash = hashlib.sha256(lane_bytes).hexdigest()
    if binary_hash != expected_lane_hash:
        raise ValueError("native solver binary differs from the frozen reference-generation SHA-256")
    development = [context for context in fixture["contexts"]
                   if context["split"] == "development"]
    if len(development) != 4:
        raise ValueError("v2 protocol requires exactly four development contexts")
    context_ids = [context.get("context_id") for context in development]
    if (any(not isinstance(value, str) or not re.fullmatch(r"development-(positive|negative)-[12]", value)
            for value in context_ids) or len(set(context_ids)) != len(context_ids)):
        raise ValueError("development context identifiers must be unique and safe relative names")
    manifest_ids = [row["context_id"] for row in protocol["context_manifest"]]
    if any(manifest_ids.count(value) != 1 for value in context_ids):
        raise ValueError("development contexts must each occur exactly once in the frozen protocol")
    for context in development:
        invested = context["invested"]
        if not isinstance(invested, list) or len(invested) != 2 or invested[0] != invested[1]:
            raise ValueError(
                f"native CLI requires equal investments for both seats in {context['context_id']}"
            )
    if OUTPUT_DIR.exists() and any(OUTPUT_DIR.iterdir()):
        raise FileExistsError(
            f"development output directory is not empty: {OUTPUT_DIR}; "
            "use a clean checkout or move the previous generation"
        )
    if REPORT.exists():
        raise FileExistsError(f"development report already exists: {REPORT}")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    for context in development:
        prefix = OUTPUT_DIR / context["context_id"]
        manifest_path = prefix.with_suffix(".tree.json")
        profile_path = prefix.with_suffix(".profile.json")
        report_path = prefix.with_suffix(".solver.json")
        invested = context["invested"]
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
        # The arguments come from the pinned fixture and the executable is copied
        # from verified bytes, preventing replacement of the caller's path.
        completed = _run_verified(command, lane_bytes)
        if completed.returncode != 0:
            raise RuntimeError(
                f"native development solve failed for {context['context_id']}: "
                f"{completed.stderr.strip()}"
            )
        if not all(path.is_file() for path in (manifest_path, profile_path, report_path)):
            raise RuntimeError(f"native outputs incomplete for {context['context_id']}")
        report = json.loads(report_path.read_text(encoding="utf-8"))
        recorded_command = list(command)
        try:
            recorded_command[0] = "<repo>/" + lane.resolve().relative_to(ROOT).as_posix()
        except ValueError:
            recorded_command[0] = "<native-lane-a>"
        for option, path in (
            ("--tree-manifest", manifest_path),
            ("--frozen-strategy", profile_path),
            ("--output", report_path),
        ):
            index = recorded_command.index(option) + 1
            recorded_command[index] = "<output>/" + path.name
        records.append({
            "context_id": context["context_id"],
            "split": context["split"],
            "coverage_expectation": context["coverage_expectation"],
            "board": context["board"],
            "range_spec_sha256": protocol["context_manifest"][
                next(i for i, row in enumerate(protocol["context_manifest"])
                     if row["context_id"] == context["context_id"])
            ]["range_spec_sha256"],
            "tree_manifest_sha256": sha256(manifest_path),
            "frozen_profile_sha256": sha256(profile_path),
            "solver_report_sha256": sha256(report_path),
            "solver_progress": report.get("progress"),
            "nash_conv_chips": report.get("metrics", {}).get("nash_conv"),
            "exploitability_chips": report.get("metrics", {}).get("exploitability_chips"),
            "br_gap_chips_by_seat": report.get("metrics", {}).get("br_gap"),
            "br_mode": report.get("metrics", {}).get("br_mode"),
            "solver_guarantee": report.get("metrics", {}).get("guarantee"),
            "command": recorded_command,
        })
    result = {
        "schema": "pe-555-prospective-economic-development-run/v2",
        "runner_source_sha256": sha256(Path(__file__).resolve()),
        "protocol_sha256": sha256(PROTOCOL),
        "fixture_sha256": sha256(FIXTURE),
        "reference_generation_sha256": reference_generation_hash,
        "native_lane_binary_sha256": binary_hash,
        "development_context_count": len(records),
        "validation_or_final_test_executed": False,
        "candidate_or_mixture_selection_performed": False,
        "execution_scope": "native solver reference generation only; no candidate economic outcomes",
        "contexts": records,
    }
    REPORT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n",
                      encoding="utf-8")
    return result


if __name__ == "__main__":
    run_development()
