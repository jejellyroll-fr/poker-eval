#!/usr/bin/env python3
"""CLI regression cases for semantic action aggregation in pe-solution-report."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path


def write_solution(path: Path, include_missing_strategy: bool = False) -> None:
    rows = ((1, (65535, 0)), (2, (0, 0))) if include_missing_strategy else (
        (1, (65535, 0)),
        (2, (65535, 0)),
    )
    with path.open("wb") as solution:
        solution.write(struct.pack("<8sIIQQ", b"PESOL001", 1, 0, len(rows), 0))
        for key, probabilities in rows:
            solution.write(struct.pack("<QI", key, len(probabilities)))
            solution.write(struct.pack("<HH", *probabilities))


def write_single_action_solution(path: Path) -> None:
    with path.open("wb") as solution:
        solution.write(struct.pack("<8sIIQQ", b"PESOL001", 1, 0, 2, 0))
        for key in (1, 2):
            solution.write(struct.pack("<QI", key, 1))
            solution.write(struct.pack("<H", 65535))


def _java_utf(text: str) -> bytes:
    raw = text.encode("utf-8")
    return struct.pack(">H", len(raw)) + raw


def _java_scalar(value, kind: str) -> bytes:
    if kind == "int":
        name, field, payload = "java.lang.Integer", b"I", struct.pack(">i", value)
    elif kind == "long":
        name, field, payload = "java.lang.Long", b"J", struct.pack(">q", value)
    else:
        name, field, payload = "java.lang.Double", b"D", struct.pack(">d", value)
    return (
        b"\xac\xed\x00\x05\x73\x72"
        + _java_utf(name)
        + b"\x00" * 8
        + b"\x02\x00\x01"
        + field
        + _java_utf("value")
        + b"\x78\x70"
        + payload
    )


def _write_mkr_archive(path: Path, entries: list[tuple[str, bytes]]) -> None:
    local_parts: list[bytes] = []
    central_parts: list[bytes] = []
    offset = 0
    for entry_name, payload in entries:
        encoded_name = b"\xfe\xff" + entry_name.encode("utf-16-be")
        deflater = zlib.compressobj(6, zlib.DEFLATED, -15)
        compressed = deflater.compress(payload) + deflater.flush()
        local = struct.pack(
            "<IHHHHHIIIHH", 0x04034B50, 20, 0x0008, 8, 0, 0,
            0, 0, 0, len(encoded_name), 0,
        ) + encoded_name + compressed + struct.pack(
            "<IIII", 0x08074B50, 0, len(compressed), len(payload)
        )
        central = struct.pack(
            "<IHHHHHHIIIHHHHHII",
            0x02014B50, 20, 20, 0x0008,
            8, 0, 0,            # method, time, date
            0,                  # crc
            len(compressed), len(payload), len(encoded_name),
            0, 0, 0, 0,         # extra, comment, disk, intattr
            0,                  # extattr
            offset,
        ) + encoded_name
        local_parts.append(local)
        central_parts.append(central)
        offset += len(local)
    central_bytes = b"".join(central_parts)
    eocd = struct.pack(
        "<IHHHHIIH", 0x06054B50, 0, 0, len(entries), len(entries),
        len(central_bytes), offset, 0,
    )
    path.write_bytes(b"".join(local_parts) + central_bytes + eocd)


def write_monker_fixture(
    tree: Path, mkr: Path, raise_code: int = 3, include_missing: bool = True,
    version: int = 20109,
) -> None:
    tree_bytes = bytearray(4)
    for value in (33487, 1, 2, 0, 1, 0, 10000, 10000):
        tree_bytes.extend(struct.pack(">I", value))
    tree_bytes.extend(struct.pack(">HHHHH", 2, 0, 0, raise_code, 0))
    tree_bytes.append(0)  # No ranges.
    tree.write_bytes(tree_bytes)

    # Java serialization of byte[][]: one root strategy slot followed by two
    # absent terminal slots. Signed half-point rows: class 0 is the absent row
    # 156/156 (all steps zero), class 1 is 0/1 (steps 100/101, sum 201), and
    # all other classes are 200/56 (steps 44/156, child order 156/44).
    class_count = 16432
    payload = bytearray(b"\xac\xed\x00\x05\x77\x04\x00\x00\x00\x1e")
    payload.extend(b"\x75\x72\x00\x02[B")
    payload.extend(b"\x00" * 8)
    payload.extend(b"\x02\x00\x00\x78\x70")
    payload.extend(struct.pack(">I", class_count * 2))
    for class_index in range(class_count):
        if class_index == 0 and include_missing:
            payload.extend((156, 156))
        elif class_index == 1:
            payload.extend((0, 1))
        else:
            payload.extend((200, 56))
    payload.extend(b"\x70\x70")
    entries = [
        ("game", _java_scalar(1, "int")),
        ("iterations", _java_scalar(1, "long")),
        ("flopBuckets", _java_scalar(0, "int")),
        ("rakepercent", _java_scalar(0.0, "double")),
        ("rakecap", _java_scalar(0.0, "double")),
        ("rakeflags", _java_scalar(0, "int")),
        ("version", _java_scalar(version, "long")),
        ("iscount", _java_scalar(class_count, "long")),
        ("isoLevel", _java_scalar(0, "int")),
        ("storedstrategy0", zlib.compress(bytes(payload))),
    ]
    _write_mkr_archive(mkr, entries)


def run_report(
    tool: Path,
    solution: Path,
    metadata: Path,
    output: Path,
    contexts: Path | None = None,
    source_sha256: str | None = None,
    ev_evidence: Path | None = None,
    ev_source: Path | None = None,
) -> dict:
    command = [
            str(tool),
            "--solution",
            str(solution),
            "--metadata",
            str(metadata),
            "--json",
            str(output),
        ]
    if contexts is not None:
        command.extend(["--contexts", str(contexts)])
    if source_sha256 is not None:
        command.extend(["--source-sha256", source_sha256])
    if ev_evidence is not None:
        command.extend(["--ev-evidence", str(ev_evidence)])
    if ev_source is not None:
        command.extend(["--ev-source", str(ev_source)])
    result = subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return json.loads(output.read_text(encoding="utf-8"))


def run_analysis_export(
    tool: Path,
    solution: Path,
    metadata: Path,
    contexts: Path,
    context_id: str,
    output: Path,
    weight_kind: str | None = None,
    ev_evidence: Path | None = None,
    ev_source: Path | None = None,
    context_artifacts: Path | None = None,
    retained_baseline_action: str | None = None,
    retained_candidate_action: str | None = None,
    retained_denominator_tolerance: str | None = None,
) -> subprocess.CompletedProcess[str]:
    command = [
            str(tool),
            "--solution",
            str(solution),
            "--metadata",
            str(metadata),
            "--contexts",
            str(contexts),
            "--analysis-context",
            context_id,
            "--analysis-jsonl",
            str(output),
        ]
    if weight_kind is not None:
        command.extend(["--analysis-weight-kind", weight_kind])
    if ev_evidence is not None:
        command.extend(["--ev-evidence", str(ev_evidence)])
    if ev_source is not None:
        command.extend(["--ev-source", str(ev_source)])
    if context_artifacts is not None:
        command.extend(["--context-artifacts", str(context_artifacts)])
    if retained_baseline_action is not None:
        command.extend([
            "--retained-value-baseline-action", retained_baseline_action,
        ])
    if retained_candidate_action is not None:
        command.extend([
            "--retained-value-candidate-action", retained_candidate_action,
        ])
    if retained_denominator_tolerance is not None:
        command.extend([
            "--retained-value-denominator-tolerance",
            retained_denominator_tolerance,
        ])
    return subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
    )


def run_exact_reach_report(
    tool: Path,
    solution: Path,
    metadata: Path,
    contexts: Path,
    artifacts: Path,
    game: Path,
    output: Path,
    analysis_context: str | None = None,
    analysis_jsonl: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    command = [
            str(tool), "--solution", str(solution),
            "--metadata", str(metadata), "--contexts", str(contexts),
            "--context-artifacts", str(artifacts), "--reach-game", str(game),
            "--json", str(output),
        ]
    if analysis_context is not None and analysis_jsonl is not None:
        command.extend([
            "--analysis-context", analysis_context,
            "--analysis-jsonl", str(analysis_jsonl),
        ])
    return subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
    )


def write_contexts(
    path: Path,
    frozen_policy_hash: str | None = None,
    game_tree_hash: str | None = None,
) -> tuple[str, str, str, str]:
    hashes = [f"sha256:{value:064x}" for value in range(1, 15)]
    if frozen_policy_hash is not None:
        hashes[3] = frozen_policy_hash
    if game_tree_hash is not None:
        hashes[2] = game_tree_hash
    columns = (
        "decision_context_hash,game_id,variant_id,deck_card_count,street_id,"
        "acting_seat,seat_count,board_card_count,board_mask,legal_action_count,"
        "canonical_game_hash,game_tree_hash,frozen_policy_hash,"
        "ordered_history_hash,seat_state_hash,pot_commitments_stacks_hash,"
        "rules_hash,payoff_hash,rake_hash,antes_hash,legal_actions_hash,"
        "range_provenance_hash,chance_provenance_hash"
    )
    values = [hashes[0], "1", "2", "52", "1", "0", "2", "3", "0x7", "2"]
    values.extend(hashes[1:])
    path.write_text(
        "schema,pe-strategy-context/v1\n"
        + columns
        + "\n"
        + ",".join(values)
        + "\n",
        encoding="utf-8",
    )
    return hashes[0], hashes[2], hashes[3], hashes[11]


def write_ev_evidence(
    path: Path,
    solution: Path,
    context_hash: str,
    policy_hash: str,
    legal_actions_hash: str,
    ev_provenance_hash: str,
    include_second_row: bool = True,
    first_row_standard_errors: str = "0.1|0.2",
    second_row_standard_errors: str = "-",
) -> None:
    solution_hash = "sha256:" + hashlib.sha256(solution.read_bytes()).hexdigest()
    path.write_text(
        "pe-trainer-ev-evidence/v1\n"
        f"solution_sha256\t{solution_hash}\n"
        "units\tbb\n"
        f"ev_provenance_sha256\t{ev_provenance_hash}\n"
        "ev_tolerance\t0.01\n"
        "uncertainty_multiplier\t1.96\n"
        "columns\trow\tinfoset_key\tdecision_context_hash\t"
        "frozen_policy_hash\tlegal_actions_hash\taction_descriptors\t"
        "conditional_action_ev\taction_ev_standard_error\n"
        f"row\t1\t{context_hash}\t{policy_hash}\t{legal_actions_hash}\t"
        f"fold|call\t0|10\t{first_row_standard_errors}\n"
        + (
            f"row\t2\t{context_hash}\t{policy_hash}\t{legal_actions_hash}\t"
            f"call|fold\t5|0\t{second_row_standard_errors}\n"
            if include_second_row else ""
        ),
        encoding="utf-8",
    )


def write_monker_ev_evidence(
    path: Path,
    mkr: Path,
    context_hash: str,
    policy_hash: str,
    legal_actions_hash: str,
    ev_provenance_hash: str,
    action_descriptors: str,
    action_evs: str,
    standard_errors: str = "-",
) -> None:
    source_hash = "sha256:" + hashlib.sha256(mkr.read_bytes()).hexdigest()
    path.write_text(
        "pe-strategy-ev-evidence/v2\n"
        "source_kind\tmonker_mkr\n"
        f"source_sha256\t{source_hash}\n"
        "units\tbb\n"
        f"ev_provenance_sha256\t{ev_provenance_hash}\n"
        "ev_tolerance\t0.01\n"
        "uncertainty_multiplier\t1.96\n"
        "columns\trow\tinfoset_key\tdecision_context_hash\t"
        "frozen_policy_hash\tlegal_actions_hash\taction_descriptors\t"
        "conditional_action_ev\taction_ev_standard_error\n"
        f"row\t0\t{context_hash}\t{policy_hash}\t{legal_actions_hash}\t"
        f"{action_descriptors}\t{action_evs}\t{standard_errors}\n",
        encoding="utf-8",
    )


def write_verified_contexts(
    root: Path, solution: Path, contexts_path: Path, artifacts_path: Path
) -> tuple[str, str, str]:
    roles = (
        "canonical_game", "game_tree", "frozen_policy", "ordered_history",
        "seat_state", "pot_commitments_stacks", "rules", "payoff", "rake",
        "antes", "legal_actions", "range_provenance", "chance_provenance",
    )
    context_hash = "sha256:" + hashlib.sha256(b"trainer-context").hexdigest()
    role_hashes: dict[str, str] = {}
    artifact_rows = [
        "schema\tpe-strategy-context-artifacts/v1\n",
        "decision_context_hash\trole\tartifact_path\n",
    ]
    for role in roles:
        artifact = root / f"context-{role}.bin"
        artifact.write_bytes(
            solution.read_bytes() if role == "frozen_policy" else role.encode()
        )
        role_hashes[role] = "sha256:" + hashlib.sha256(artifact.read_bytes()).hexdigest()
        artifact_rows.append(f"{context_hash}\t{role}\t{artifact}\n")
    columns = (
        "decision_context_hash,game_id,variant_id,deck_card_count,street_id,"
        "acting_seat,seat_count,board_card_count,board_mask,legal_action_count,"
        "canonical_game_hash,game_tree_hash,frozen_policy_hash,"
        "ordered_history_hash,seat_state_hash,pot_commitments_stacks_hash,"
        "rules_hash,payoff_hash,rake_hash,antes_hash,legal_actions_hash,"
        "range_provenance_hash,chance_provenance_hash"
    )
    values = [context_hash, "1", "2", "52", "1", "0", "2", "3", "0x7", "2"]
    values.extend(role_hashes[role] for role in roles)
    contexts_path.write_text(
        "schema,pe-strategy-context/v1\n" + columns + "\n"
        + ",".join(values) + "\n",
        encoding="utf-8",
    )
    artifacts_path.write_text("".join(artifact_rows), encoding="utf-8")
    return context_hash, role_hashes["game_tree"], role_hashes["frozen_policy"]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tool", type=Path, required=True)
    parser.add_argument("--trainer", type=Path)
    parser.add_argument(
        "--monker-archive-supported",
        choices=("ON", "OFF"),
        default="ON",
    )
    args = parser.parse_args()
    tool = args.tool.resolve()
    trainer = args.trainer.resolve() if args.trainer else None

    with tempfile.TemporaryDirectory(prefix="pe-solution-report-") as temporary:
        root = Path(temporary)
        solution = root / "fixture.pe_sol"
        metadata = root / "metadata.csv"
        output = root / "report.json"
        write_solution(solution)

        prefix = "key,street,board,weight,flop,runout,actions,context_id,policy_hash,tree_hash\n"
        context = "sha256:context,sha256:policy,sha256:tree"
        metadata.write_text(
            prefix
            + f"1,flop,AsKd2c,1.0,AsKd2c,,fold|call,{context}\n"
            + f"2,flop,AsKd2c,1.0,AsKd2c,,call|fold,{context}\n",
            encoding="utf-8",
        )
        report = run_report(tool, solution, metadata, output)
        assert report["schema"] == "pe-solution-report/v5"
        computed_hash = "sha256:" + hashlib.sha256(solution.read_bytes()).hexdigest()
        assert report["source_hash_status"] == "computed"
        assert report["source_artifacts"] == {
            "solution_sha256": computed_hash,
            "monker_tree_sha256": None,
            "monker_mkr_sha256": None,
        }
        assert len(report["groups"]) == 1, "permuted equivalent actions should aggregate"
        group = report["groups"][0]
        assert group["action_descriptors"] == ["call", "fold"]
        assert group["action_frequency"] == [0.5, 0.5]
        assert group["context_id"] == "sha256:context"
        assert group["policy_hash"] == "sha256:policy"
        assert group["tree_hash"] == "sha256:tree"
        assert group["strategy_rows_expected"] == 2
        assert group["strategy_rows_available"] == 2
        assert group["missing_strategy_rows"] == 0
        assert group["weight_source"] == "metadata_weight_unverified"
        assert group["conditional_action_ev_available"] is False
        assert group["conditional_ev_coverage"] == {
            "strategy_rows_expected": 2,
            "strategy_rows_available": 2,
            "rows_with_conditional_ev": 0,
            "coverage_rate": 0,
            "rows_with_ev_uncertainty": 0,
            "status": "not_provided_by_source",
        }

        # Native analysis summaries use the domain reach aggregator, retain
        # zero-reach rows in coverage, and keep partial EV coverage explicit.
        contexts = root / "contexts.csv"
        solution_policy_hash = "sha256:" + hashlib.sha256(
            solution.read_bytes()
        ).hexdigest()
        context_hash, tree_hash, policy_hash, legal_actions_hash = \
            write_contexts(contexts, solution_policy_hash)
        metadata.write_text(
            prefix
            + f"1,flop,AsKd2c,2.0,AsKd2c,,fold|call,"
              f"{context_hash},{policy_hash},{tree_hash}\n"
            + f"2,flop,AsKd2c,0.0,AsKd2c,,call|fold,"
              f"{context_hash},{policy_hash},{tree_hash}\n",
            encoding="utf-8",
        )
        ev_evidence = root / "conditional-ev.tsv"
        write_ev_evidence(
            ev_evidence, solution, context_hash, policy_hash,
            legal_actions_hash, "sha256:" + "e" * 64,
            include_second_row=False,
        )
        analysis_rows = root / "analysis-rows.jsonl"
        analysis_result = run_analysis_export(
            tool, solution, metadata, contexts, context_hash, analysis_rows,
            weight_kind="realization_reach", ev_evidence=ev_evidence,
        )
        assert analysis_result.returncode == 0, analysis_result.stderr
        analysis_report = json.loads(analysis_result.stdout)
        assert analysis_report["schema"] == "pe-solution-report/v9"
        summary = analysis_report["strategy_analysis"]
        assert summary["weight_kind"] == "realization_reach"
        assert summary["weight_semantics_status"] == "caller_declared_unverified"
        assert summary["coverage"]["rows_expected"] == 2
        assert summary["coverage"]["rows_read"] == 2
        assert summary["coverage"]["rows_positive_reach"] == 1
        assert summary["coverage"]["rows_zero_reach"] == 1
        assert summary["coverage"]["reach_weight_sum"] == 2.0
        assert summary["coverage"]["conditional_ev"]["rows_with_ev"] == 1
        assert summary["coverage"]["rows_without_ev"] == 1
        assert summary["coverage"]["conditional_ev_coverage_rate"] == 0.5
        assert summary["coverage"]["conditional_ev"]["status"] == "partial_source_coverage"
        assert summary["actions"][0]["action"] == "call"
        assert summary["actions"][0]["weighted_probability"] == 0.0
        assert summary["actions"][0]["mean_conditional_ev"] == 10.0
        assert summary["actions"][1]["action"] == "fold"
        assert summary["actions"][1]["weighted_probability"] == 1.0
        assert summary["actions"][1]["mean_conditional_ev"] == 0.0
        assert summary["complete_ev"]["mean_policy_value"] == 0.0
        assert summary["complete_ev"]["mean_best_action_value"] == 10.0
        assert summary["complete_ev"]["mean_regret"] == 10.0
        exported_rows = [
            json.loads(line) for line in analysis_rows.read_text(
                encoding="utf-8"
            ).splitlines()
        ]
        assert len(exported_rows) == 2
        assert exported_rows[0]["conditional_action_ev_available"] is True
        assert exported_rows[0]["ev_source_digest_verified"] is False
        assert exported_rows[1]["conditional_action_ev_available"] is False
        expected_partial_eligibility = {
            "schema": "pe-strategy-analysis-eligibility/v1",
            "display": True,
            "weighted_aggregation": True,
            "economic_grading": False,
            "full_tree_navigation": False,
            "refusal_reasons": [
                "context_artifacts_unverified",
                "abstraction_only",
                "partial_conditional_ev",
                "ev_units_or_provenance_unverified",
                "full_tree_transitions_unverified",
            ],
        }
        assert summary["eligibility"] == expected_partial_eligibility
        assert all(
            row["eligibility"] == expected_partial_eligibility
            for row in exported_rows
        )

        swapped_analysis_evidence = root / "swapped-analysis-ev.tsv"
        swapped_analysis_evidence.write_text(
            ev_evidence.read_text(encoding="utf-8").replace(
                "fold|call\t0|10", "call|fold\t0|10", 1
            ),
            encoding="utf-8",
        )
        swapped_analysis_rows = root / "swapped-analysis-rows.jsonl"
        swapped_analysis = run_analysis_export(
            tool, solution, metadata, contexts, context_hash,
            swapped_analysis_rows, weight_kind="realization_reach",
            ev_evidence=swapped_analysis_evidence,
        )
        assert swapped_analysis.returncode != 0
        assert not swapped_analysis_rows.exists()

        # Retained-value fields are opt-in. The native report binds the
        # fixed-action policies to the same complete EV/reach support. Since
        # absent standard errors do not establish exactness, the value remains
        # reportable while recovery is marked inconclusive.
        retained_metadata = root / "retained-metadata.csv"
        retained_metadata.write_text(
            prefix
            + f"1,flop,AsKd2c,2.0,AsKd2c,,fold|call,"
              f"{context_hash},{policy_hash},{tree_hash}\n"
            + f"2,flop,AsKd2c,1.0,AsKd2c,,call|fold,"
              f"{context_hash},{policy_hash},{tree_hash}\n",
            encoding="utf-8",
        )
        retained_evidence = root / "retained-conditional-ev.tsv"
        write_ev_evidence(
            retained_evidence, solution, context_hash, policy_hash,
            legal_actions_hash, "sha256:" + "f" * 64,
            first_row_standard_errors="-",
            second_row_standard_errors="-",
        )
        retained_result = run_analysis_export(
            tool, solution, retained_metadata, contexts, context_hash,
            analysis_rows, weight_kind="realization_reach",
            ev_evidence=retained_evidence,
            retained_baseline_action="fold",
            retained_candidate_action="call",
            retained_denominator_tolerance="0.001",
        )
        assert retained_result.returncode == 0, retained_result.stderr
        retained_report = json.loads(retained_result.stdout)
        assert retained_report["schema"] == "pe-solution-report/v11"
        retained = retained_report["retained_value"]
        assert retained["schema"] == "pe-strategy-retained-value/v1"
        assert retained["scope"] == "decision_conditional"
        assert retained["uncertainty"] == {
            "status": "unknown",
            "denominator_tolerance": 0.001,
            "multiplier": None,
        }
        assert retained["policies"]["baseline"]["value"] == 0.0
        assert retained["policies"]["reference"]["value"] == 5.0 / 3.0
        assert retained["policies"]["candidate"]["value"] == 25.0 / 3.0
        assert retained["policies"]["candidate"]["minus_source"] == 20.0 / 3.0
        assert retained["recovery"]["status"] == "inconclusive"
        assert retained["recovery"]["ratio"] is None
        assert retained["coverage"]["rows_with_common_support"] == 2
        assert retained["coverage"]["coverage_rate"] == 1.0
        assert retained["provenance"]["common_support_sha256"].startswith(
            "sha256:"
        )
        assert retained["independent_global_evaluation"] == {
            "status": "not_evaluated_by_pe-solution-report",
            "policy_ev": None,
            "br_gap": None,
            "nashconv": None,
            "exploitability": None,
        }
        estimated_evidence = root / "retained-estimated-ev.tsv"
        write_ev_evidence(
            estimated_evidence, solution, context_hash, policy_hash,
            legal_actions_hash, "sha256:" + "a" * 64,
            first_row_standard_errors="0.1|0.2",
            second_row_standard_errors="0.3|0.4",
        )
        estimated_result = run_analysis_export(
            tool, solution, retained_metadata, contexts, context_hash,
            analysis_rows, weight_kind="realization_reach",
            ev_evidence=estimated_evidence,
            retained_baseline_action="fold",
            retained_candidate_action="call",
            retained_denominator_tolerance="0.001",
        )
        assert estimated_result.returncode == 0, estimated_result.stderr
        estimated = json.loads(estimated_result.stdout)["retained_value"]
        assert estimated["uncertainty"]["status"] == "estimated"
        assert estimated["uncertainty"]["multiplier"] == 1.96
        assert estimated["recovery"]["status"] == "defined"

        partial_evidence = root / "retained-partial-uncertainty-ev.tsv"
        write_ev_evidence(
            partial_evidence, solution, context_hash, policy_hash,
            legal_actions_hash, "sha256:" + "b" * 64,
            first_row_standard_errors="0.1|0.2",
            second_row_standard_errors="-",
        )
        partial_result = run_analysis_export(
            tool, solution, retained_metadata, contexts, context_hash,
            analysis_rows, weight_kind="realization_reach",
            ev_evidence=partial_evidence,
            retained_baseline_action="fold",
            retained_candidate_action="call",
        )
        assert partial_result.returncode == 0, partial_result.stderr
        partial = json.loads(partial_result.stdout)["retained_value"]
        assert partial["uncertainty"]["status"] == "unknown"
        assert partial["uncertainty"]["multiplier"] is None
        assert partial["recovery"]["status"] == "inconclusive"
        assert partial["recovery"]["ratio"] is None

        invalid_action_result = run_analysis_export(
            tool, solution, retained_metadata, contexts, context_hash,
            analysis_rows, weight_kind="realization_reach",
            ev_evidence=retained_evidence,
            retained_baseline_action="all_in",
            retained_candidate_action="call",
        )
        assert invalid_action_result.returncode != 0

        # Exact realization reach joins a caller-supplied tree to native
        # strategy rows only after source, context, actor, and action-order
        # identities match. Two distinct histories at key 2 are aggregated.
        reach_solution = root / "reach.pe_sol"
        with reach_solution.open("wb") as stream:
            stream.write(struct.pack("<8sIIQQ", b"PESOL001", 1, 0, 2, 0))
            stream.write(struct.pack("<QIHH", 1, 2, 32768, 32767))
            stream.write(struct.pack("<QIHH", 2, 2, 65535, 0))
        reach_contexts = root / "reach-contexts.csv"
        reach_artifacts = root / "reach-context-artifacts.tsv"
        reach_context, reach_tree, reach_policy = write_verified_contexts(
            root, reach_solution, reach_contexts, reach_artifacts
        )
        reach_metadata = root / "reach-metadata.csv"
        reach_metadata.write_text(
            prefix
            + f"1,flop,AsKd2c,1.0,AsKd2c,,fold|call,{reach_context},"
              f"{reach_policy},{reach_tree}\n"
            + f"2,flop,AsKd2c,1.0,AsKd2c,,call|fold,{reach_context},"
              f"{reach_policy},{reach_tree}\n",
            encoding="utf-8",
        )
        range_hash = "sha256:" + hashlib.sha256(b"range_provenance").hexdigest()
        chance_hash = "sha256:" + hashlib.sha256(b"chance_provenance").hexdigest()
        reach_game = root / "reach-game.tsv"
        reach_source_hash = "sha256:" + hashlib.sha256(
            reach_solution.read_bytes()
        ).hexdigest()
        reach_game.write_text(
            "pe-external-game/v1\n"
            "players=2\nroot=0\n"
            f"source_sha256={reach_source_hash}\n"
            f"tree_sha256={reach_tree}\n"
            f"range_provenance_sha256={range_hash}\n"
            f"chance_provenance_sha256={chance_hash}\n"
            "nodes=9\n"
            f"node\t0\tdecision\t1\t0\t{reach_context}\t{reach_context}"
            "\tfold|call\t1,2\n"
            "node\t1\tterminal\n"
            "node\t2\tchance\t0.25|0.75\t3,4\n"
            f"node\t3\tdecision\t2\t0\t{reach_context}\t{reach_context}"
            "\tcall|fold\t5,6\n"
            f"node\t4\tdecision\t2\t0\t{reach_context}\t{reach_context}"
            "\tcall|fold\t7,8\n"
            "node\t5\tterminal\nnode\t6\tterminal\n"
            "node\t7\tterminal\nnode\t8\tterminal\n",
            encoding="utf-8",
            newline="\r\n",
        )
        reach_output = root / "exact-reach-report.json"
        reach_analysis = root / "exact-reach-analysis.jsonl"
        reach_result = run_exact_reach_report(
            tool, reach_solution, reach_metadata, reach_contexts,
            reach_artifacts, reach_game, reach_output,
            reach_context, reach_analysis,
        )
        assert reach_result.returncode == 0, reach_result.stderr
        reach_report = json.loads(reach_output.read_text(encoding="utf-8"))
        assert reach_report["schema"] == "pe-solution-report/v10"
        assert reach_report["exact_realization_reach"]["scope"] == "reach_only"
        assert reach_report["exact_realization_reach"]["decision_nodes"] == 3
        assert reach_report["groups"][0]["weight_source"] == "exact_realization_reach"
        assert abs(reach_report["groups"][0]["weight"] - 1.5) < 0.0001
        reach_summary = reach_report["strategy_analysis"]
        assert reach_summary["weight_semantics_status"] == (
            "exact_traversal_for_supplied_game_and_context_artifacts_verified"
        )
        assert abs(reach_summary["coverage"]["reach_weight_sum"] - 1.5) < 0.0001
        reach_rows = [
            json.loads(line)
            for line in reach_analysis.read_text(encoding="utf-8").splitlines()
        ]
        assert len(reach_rows) == 2
        assert all(
            row["weight_semantics_status"]
            == "exact_traversal_for_supplied_game_and_context_artifacts_verified"
            for row in reach_rows
        )
        expected_abstraction_eligibility = {
            "schema": "pe-strategy-analysis-eligibility/v1",
            "display": True,
            "weighted_aggregation": True,
            "economic_grading": False,
            "full_tree_navigation": False,
            "refusal_reasons": [
                "abstraction_only",
                "conditional_ev_unavailable",
                "ev_units_or_provenance_unverified",
                "full_tree_transitions_unverified",
            ],
        }
        assert reach_summary["eligibility"] == expected_abstraction_eligibility
        assert all(
            row["eligibility"] == expected_abstraction_eligibility
            for row in reach_rows
        )

        # Version 2 preserves concrete private-card identity while reach is
        # aggregated over histories that share one native infoset key.
        reach_game_v2 = root / "reach-game-v2.tsv"
        reach_v2_lines = []
        for line in reach_game.read_text(encoding="utf-8").splitlines():
            if line == "pe-external-game/v1":
                line = "pe-external-game/v2"
            if line.startswith("nodes="):
                reach_v2_lines.append("hand_card_count=2")
            if line.startswith("node\t") and "\tdecision\t" in line:
                line += "\t0x18"
            reach_v2_lines.append(line)
        reach_game_v2.write_text("\n".join(reach_v2_lines) + "\n",
                                 encoding="utf-8")
        reach_v2_output = root / "exact-reach-v2-report.json"
        reach_v2_analysis = root / "exact-reach-v2-analysis.jsonl"
        reach_v2_result = run_exact_reach_report(
            tool, reach_solution, reach_metadata, reach_contexts,
            reach_artifacts, reach_game_v2, reach_v2_output,
            reach_context, reach_v2_analysis,
        )
        assert reach_v2_result.returncode == 0, reach_v2_result.stderr
        reach_v2_report = json.loads(
            reach_v2_output.read_text(encoding="utf-8")
        )
        reach_v2_rows = [
            json.loads(line)
            for line in reach_v2_analysis.read_text(
                encoding="utf-8"
            ).splitlines()
        ]
        expected_concrete_frequency_eligibility = {
            "schema": "pe-strategy-analysis-eligibility/v1",
            "display": True,
            "weighted_aggregation": True,
            "economic_grading": False,
            "full_tree_navigation": False,
            "refusal_reasons": [
                "conditional_ev_unavailable",
                "ev_units_or_provenance_unverified",
                "full_tree_transitions_unverified",
            ],
        }
        assert reach_v2_report["strategy_analysis"]["eligibility"] == (
            expected_concrete_frequency_eligibility
        )
        assert all(
            row["eligibility"] == expected_concrete_frequency_eligibility
            for row in reach_v2_rows
        )
        assert [row["hand_mapping"] for row in reach_v2_rows] == [
            "concrete_mask", "concrete_mask"
        ]
        assert [row["hand_card_count"] for row in reach_v2_rows] == [2, 2]
        assert [row["hand_id"] for row in reach_v2_rows] == [
            "0x0000000000000018", "0x0000000000000018"
        ]
        assert abs(reach_v2_rows[0]["reach_weight"] - 1.0) < 1e-12
        assert abs(reach_v2_rows[1]["reach_weight"] - (32767 / 65535)) < 1e-12
        assert all(
            row["hand_mapping_sha256"] ==
            "sha256:" + hashlib.sha256(reach_game_v2.read_bytes()).hexdigest()
            for row in reach_v2_rows
        )

        # The concrete-mask contract also carries the declared hole-card
        # count for Omaha and six-card variants. These masks use cards outside
        # the fixture's public board and exercise the same bounded row stream.
        for card_count, hand_mask in ((4, "0xf00"), (6, "0xfc0")):
            multivariant_lines = []
            for line in reach_v2_lines:
                if line.startswith("hand_card_count="):
                    line = f"hand_card_count={card_count}"
                elif line.startswith("node\t") and "\tdecision\t" in line:
                    line = line.rsplit("\t", 1)[0] + f"\t{hand_mask}"
                multivariant_lines.append(line)
            multivariant_game = root / f"reach-game-v2-{card_count}c.tsv"
            multivariant_game.write_text(
                "\n".join(multivariant_lines) + "\n", encoding="utf-8"
            )
            multivariant_output = root / f"exact-reach-v2-{card_count}c.json"
            multivariant_analysis = root / f"exact-reach-v2-{card_count}c.jsonl"
            multivariant_result = run_exact_reach_report(
                tool, reach_solution, reach_metadata, reach_contexts,
                reach_artifacts, multivariant_game, multivariant_output,
                reach_context, multivariant_analysis,
            )
            assert multivariant_result.returncode == 0, multivariant_result.stderr
            multivariant_rows = [
                json.loads(line)
                for line in multivariant_analysis.read_text(
                    encoding="utf-8"
                ).splitlines()
            ]
            assert len(multivariant_rows) == 2
            assert all(row["hand_mapping"] == "concrete_mask"
                       for row in multivariant_rows)
            assert all(row["hand_card_count"] == card_count
                       for row in multivariant_rows)
            assert all(row["hand_id"] == f"0x{int(hand_mask, 16):016x}"
                       for row in multivariant_rows)

        # A native abstraction key that spans two concrete hands is rejected
        # before the report or JSONL output is created.
        ambiguous_game = root / "reach-game-v2-ambiguous.tsv"
        ambiguous_lines = [
            line.replace("\t0x18", "\t0x60")
            if line.startswith("node\t4\tdecision\t") else line
            for line in reach_v2_lines
        ]
        ambiguous_game.write_text("\n".join(ambiguous_lines) + "\n",
                                  encoding="utf-8")
        ambiguous_output = root / "ambiguous-v2-report.json"
        ambiguous_analysis = root / "ambiguous-v2-analysis.jsonl"
        ambiguous_result = run_exact_reach_report(
            tool, reach_solution, reach_metadata, reach_contexts,
            reach_artifacts, ambiguous_game, ambiguous_output,
            reach_context, ambiguous_analysis,
        )
        assert ambiguous_result.returncode != 0
        assert not ambiguous_output.exists()
        assert not ambiguous_analysis.exists()

        # A positional action permutation is rejected by the strict adapter.
        bad_reach_game = root / "reach-game-bad-order.tsv"
        bad_reach_game.write_text(
            reach_game.read_text(encoding="utf-8").replace(
                "\tfold|call\t1,2", "\tcall|fold\t1,2", 1
            ),
            encoding="utf-8",
        )
        bad_result = run_exact_reach_report(
            tool, reach_solution, reach_metadata, reach_contexts,
            reach_artifacts, bad_reach_game, root / "bad-reach-report.json",
        )
        assert bad_result.returncode != 0

        # 60-byte valid source forces SHA-256 padding across an extra block.
        boundary_solution = root / "sha_padding_boundary.pe_sol"
        boundary_metadata = root / "sha_padding_metadata.csv"
        boundary_output = root / "sha_padding_report.json"
        write_single_action_solution(boundary_solution)
        boundary_metadata.write_text(
            "key,street,board,weight,flop,runout,actions,context_id,policy_hash,tree_hash\n"
            "1,flop,AsKd2c,1.0,AsKd2c,,fold,sha256:context,sha256:policy,sha256:tree\n"
            "2,flop,AsKd2c,1.0,AsKd2c,,fold,sha256:context,sha256:policy,sha256:tree\n",
            encoding="utf-8",
        )
        boundary_report = run_report(
            tool, boundary_solution, boundary_metadata, boundary_output
        )
        assert boundary_solution.stat().st_size == 60
        assert boundary_report["source_artifacts"]["solution_sha256"] == (
            "sha256:" + hashlib.sha256(boundary_solution.read_bytes()).hexdigest()
        )

        source_hash = "sha256:" + "a" * 64
        report = run_report(tool, solution, metadata, output,
                            source_sha256=computed_hash)
        assert report["source_artifacts"]["solution_sha256"] == computed_hash
        assert report["source_hash_status"] == "verified_expected"

        mismatch = subprocess.run(
            [str(tool), "--solution", str(solution), "--metadata", str(metadata),
             "--source-sha256", source_hash],
            check=False,
            capture_output=True,
            text=True,
        )
        assert mismatch.returncode != 0, "an incorrect source hash must be rejected"

        # Monker's two input hashes are a pair and are checked before parsing.
        monker_tree = root / "fixture.tree"
        monker_mkr = root / "fixture.mkr"
        write_monker_fixture(monker_tree, monker_mkr)
        monker_report = subprocess.run(
            [str(tool), "--monker-tree", str(monker_tree), "--monker-mkr",
             str(monker_mkr)],
            check=False,
            capture_output=True,
            text=True,
        )
        if args.monker_archive_supported == "ON":
            assert monker_report.returncode == 0, monker_report.stderr
            monker_document = json.loads(monker_report.stdout)
            assert monker_document["schema"] == "pe-solution-report/v7"
            monker_group = monker_document["groups"][0]
            assert monker_group["source_action_labels"] == ["fold", "all_in"]
            assert monker_group["source_action_labels_status"] == "source_encoding_only"
            assert monker_group["strategy_rows_expected"] == 16432
            assert monker_group["strategy_rows_available"] == 16431
            assert monker_group["missing_strategy_rows"] == 1
            provenance = monker_group["row_encoding_provenance"]
            assert provenance["source_encoding"] == "byte_quantized"
            assert provenance["decoder_version"] == 2
            assert provenance["decoding"] == (
                "signed_half_points_reversed_child_order"
            )
            assert provenance["byte_quantized_rows"] == 16431
            assert provenance["unspecified_rows"] == 1
            assert provenance["decoded_frequency_steps"]["unit"] == "half_point"
            assert provenance["decoded_frequency_steps"]["min"] == 200
            assert provenance["decoded_frequency_steps"]["max"] == 201
            assert abs(provenance["decoded_frequency_steps"]["mean"] -
                       (200 + 1 / 16431)) < 1e-9
            assert provenance[
                "probabilities_normalized_from_decoded_steps"
            ] is True
            assert provenance["quantization_error_bound_per_action"] == 0.0025

            # Unknown or stale Monker metadata versions fail closed in the
            # strict report lane instead of being decoded with this reader.
            bad_tree = root / "unsupported-version.tree"
            bad_mkr = root / "unsupported-version.mkr"
            write_monker_fixture(
                bad_tree, bad_mkr, version=20108
            )
            bad_report = subprocess.run(
                [str(tool), "--monker-tree", str(bad_tree),
                 "--monker-mkr", str(bad_mkr)],
                check=False, capture_output=True, text=True,
            )
            assert bad_report.returncode != 0

            # The analysis stream only exports a class when the source has a
            # stored byte row and its exact tree/policy/context hashes bind.
            analysis_tree = root / "analysis.tree"
            analysis_mkr = root / "analysis.mkr"
            write_monker_fixture(
                analysis_tree, analysis_mkr, include_missing=False
            )
            analysis_tree_hash = "sha256:" + hashlib.sha256(
                analysis_tree.read_bytes()
            ).hexdigest()
            analysis_mkr_hash = "sha256:" + hashlib.sha256(
                analysis_mkr.read_bytes()
            ).hexdigest()
            monker_contexts = root / "monker-contexts.csv"
            monker_context_hash, _, _, monker_legal_actions_hash = write_contexts(
                monker_contexts, analysis_mkr_hash, analysis_tree_hash
            )
            monker_metadata = root / "monker-metadata.csv"
            metadata_rows = [
                "key,street,board,weight,flop,runout,actions,context_id,"
                "policy_hash,tree_hash"
            ]
            metadata_rows.extend(
                f"{class_index},flop,AsKd2c,1.0,AsKd2c,,"
                f"fold|all_in_raise_to:100bb:reopens,{monker_context_hash},"
                f"{analysis_mkr_hash},{analysis_tree_hash}"
                for class_index in range(16432)
            )
            monker_metadata.write_text(
                "\n".join(metadata_rows) + "\n", encoding="utf-8"
            )
            monker_ev_source = root / "monker-ev-source.bin"
            monker_ev_source.write_bytes(b"bounded Monker conditional EV fixture")
            monker_ev_provenance_hash = "sha256:" + hashlib.sha256(
                monker_ev_source.read_bytes()
            ).hexdigest()
            monker_ev_evidence = root / "monker-conditional-ev.tsv"
            write_monker_ev_evidence(
                monker_ev_evidence, analysis_mkr, monker_context_hash,
                analysis_mkr_hash, monker_legal_actions_hash,
                monker_ev_provenance_hash,
                "fold|all_in_raise_to:100bb:reopens", "0|10", "0.1|0.2",
            )
            monker_analysis_rows = root / "monker-analysis.jsonl"
            monker_analysis = subprocess.run(
                [
                    str(tool), "--monker-tree", str(analysis_tree),
                    "--monker-mkr", str(analysis_mkr),
                    "--metadata", str(monker_metadata),
                    "--contexts", str(monker_contexts),
                    "--analysis-context", monker_context_hash,
                    "--analysis-jsonl", str(monker_analysis_rows),
                    "--ev-evidence", str(monker_ev_evidence),
                    "--ev-source", str(monker_ev_source),
                ],
                check=False, capture_output=True, text=True,
            )
            assert monker_analysis.returncode == 0, monker_analysis.stderr
            monker_document = json.loads(monker_analysis.stdout)
            monker_summary = monker_document["strategy_analysis"]
            assert monker_summary["source_sha256"] == analysis_mkr_hash
            assert monker_summary["decoder_version"] == 2
            assert monker_summary["weight_kind"] == "unit_fallback_unverified"
            assert monker_summary["weight_semantics_status"] == (
                "synthetic_unverified_fallback"
            )
            assert monker_summary["coverage"]["rows_expected"] == 16432
            assert monker_summary["coverage"]["rows_read"] == 16432
            assert monker_summary["coverage"]["conditional_ev"][
                "rows_with_ev"
            ] == 1
            assert monker_summary["coverage"]["conditional_ev"][
                "rows_with_uncertainty"
            ] == 1
            assert monker_summary["coverage"]["rows_without_ev"] == 16431
            assert abs(monker_summary["coverage"]["conditional_ev_coverage_rate"] -
                       (1 / 16432)) < 1e-12
            assert monker_summary["actions"][0]["action"].startswith(
                "all_in_raise_to:"
            )
            assert monker_summary["actions"][0]["conditional_ev_reach_weight"] == 1
            assert monker_summary["actions"][0]["mean_conditional_ev"] == 10
            with monker_analysis_rows.open(encoding="utf-8") as analysis_file:
                first_monker_row = json.loads(analysis_file.readline())
            assert first_monker_row["hand_mapping"] == "abstraction_key"
            assert first_monker_row["hand_id"] == "0x0000000000000000"
            assert first_monker_row["source_row_encoding"] == "byte_quantized"
            assert first_monker_row["decoder_version"] == 2
            assert first_monker_row["conditional_action_ev_available"] is True
            assert first_monker_row["conditional_action_ev_status"] == (
                "bound_to_source_context_and_actions"
            )
            assert first_monker_row["ev_source_digest_verified"] is True
            assert [action["conditional_action_ev"] for action in
                    first_monker_row["action_probabilities"]] == [10, 0]
            assert first_monker_row["decision_context"]["hashes"]["game_tree"] == (
                analysis_tree_hash
            )
            expected_monker_eligibility = {
                "schema": "pe-strategy-analysis-eligibility/v1",
                "display": True,
                "weighted_aggregation": False,
                "economic_grading": False,
                "full_tree_navigation": False,
                "refusal_reasons": [
                    "context_artifacts_unverified",
                    "abstraction_only",
                    "unverified_weights",
                    "partial_conditional_ev",
                    "full_tree_transitions_unverified",
                ],
            }
            assert monker_summary["eligibility"] == expected_monker_eligibility
            assert first_monker_row["eligibility"] == expected_monker_eligibility

            wrong_monker_evidence = root / "wrong-monker-actions.tsv"
            write_monker_ev_evidence(
                wrong_monker_evidence, analysis_mkr, monker_context_hash,
                analysis_mkr_hash, monker_legal_actions_hash,
                monker_ev_provenance_hash, "fold|call", "0|10",
            )
            preserved_monker_output = root / "preserved-monker-analysis.jsonl"
            preserved_monker_output.write_text("keep existing output\n")
            rejected_monker_evidence = subprocess.run(
                [
                    str(tool), "--monker-tree", str(analysis_tree),
                    "--monker-mkr", str(analysis_mkr),
                    "--metadata", str(monker_metadata),
                    "--contexts", str(monker_contexts),
                    "--analysis-context", monker_context_hash,
                    "--analysis-jsonl", str(preserved_monker_output),
                    "--ev-evidence", str(wrong_monker_evidence),
                ],
                check=False, capture_output=True, text=True,
            )
            assert rejected_monker_evidence.returncode != 0
            assert preserved_monker_output.read_text() == "keep existing output\n"

            missing_tree = root / "missing-analysis.tree"
            missing_mkr = root / "missing-analysis.mkr"
            write_monker_fixture(missing_tree, missing_mkr)
            missing_tree_hash = "sha256:" + hashlib.sha256(
                missing_tree.read_bytes()
            ).hexdigest()
            missing_mkr_hash = "sha256:" + hashlib.sha256(
                missing_mkr.read_bytes()
            ).hexdigest()
            missing_contexts = root / "missing-monker-contexts.csv"
            missing_context_hash, _, _, _ = write_contexts(
                missing_contexts, missing_mkr_hash, missing_tree_hash
            )
            missing_metadata = root / "missing-monker-metadata.csv"
            missing_metadata.write_text(
                "\n".join([
                    "key,street,board,weight,flop,runout,actions,context_id,"
                    "policy_hash,tree_hash",
                    *(
                        f"{class_index},flop,AsKd2c,1.0,AsKd2c,,"
                        f"fold|all_in_raise_to:100bb:reopens,"
                        f"{missing_context_hash},{missing_mkr_hash},"
                        f"{missing_tree_hash}"
                        for class_index in range(16432)
                    ),
                ]) + "\n", encoding="utf-8"
            )
            missing_output = root / "missing-monker-analysis.jsonl"
            missing_output.write_text("preserve this file\n", encoding="utf-8")
            missing_analysis = subprocess.run(
                [
                    str(tool), "--monker-tree", str(missing_tree),
                    "--monker-mkr", str(missing_mkr),
                    "--metadata", str(missing_metadata),
                    "--contexts", str(missing_contexts),
                    "--analysis-context", missing_context_hash,
                    "--analysis-jsonl", str(missing_output),
                ],
                check=False, capture_output=True, text=True,
            )
            assert missing_analysis.returncode != 0
            assert missing_output.read_text(encoding="utf-8") == (
                "preserve this file\n"
            )

            # Preserve source-level pot fractions without claiming canonical
            # domain action semantics that require the full betting context.
            sized_tree = root / "sized.tree"
            sized_mkr = root / "sized.mkr"
            write_monker_fixture(sized_tree, sized_mkr, raise_code=40050)
            sized_report = subprocess.run(
                [str(tool), "--monker-tree", str(sized_tree), "--monker-mkr",
                 str(sized_mkr)],
                check=False,
                capture_output=True,
                text=True,
            )
            assert sized_report.returncode == 0, sized_report.stderr
            sized_group = json.loads(sized_report.stdout)["groups"][0]
            assert sized_group["source_action_labels"] == [
                "fold", "raise_pot_fraction:0.5"
            ]
            sized_tree_hash = "sha256:" + hashlib.sha256(
                sized_tree.read_bytes()
            ).hexdigest()
            sized_mkr_hash = "sha256:" + hashlib.sha256(
                sized_mkr.read_bytes()
            ).hexdigest()
            sized_contexts = root / "sized-contexts.csv"
            sized_context, _, _, _ = write_contexts(
                sized_contexts, sized_mkr_hash, sized_tree_hash
            )
            sized_metadata = root / "sized-monker-metadata.csv"
            sized_metadata.write_text(
                "\n".join([
                    "key,street,board,weight,flop,runout,actions,context_id,"
                    "policy_hash,tree_hash",
                    *(
                        f"{class_index},flop,AsKd2c,1.0,AsKd2c,,"
                        f"fold|raise_to:2bb,{sized_context},"
                        f"{sized_mkr_hash},{sized_tree_hash}"
                        for class_index in range(16432)
                    ),
                ]) + "\n", encoding="utf-8"
            )
            sized_output = root / "sized-monker-analysis.jsonl"
            sized_output.write_text("preserve sized output\n", encoding="utf-8")
            sized_analysis = subprocess.run(
                [
                    str(tool), "--monker-tree", str(sized_tree),
                    "--monker-mkr", str(sized_mkr),
                    "--metadata", str(sized_metadata),
                    "--contexts", str(sized_contexts),
                    "--analysis-context", sized_context,
                    "--analysis-jsonl", str(sized_output),
                ],
                check=False, capture_output=True, text=True,
            )
            assert sized_analysis.returncode != 0, (
                "unknown Monker action sizing must not produce a gradeable row"
            )
            assert sized_output.read_text() == "preserve sized output\n"
        else:
            assert monker_report.returncode != 0, (
                "compressed Monker archives must be unavailable without zlib"
            )
        tree_hash = "sha256:" + hashlib.sha256(monker_tree.read_bytes()).hexdigest()
        mkr_hash = "sha256:" + hashlib.sha256(monker_mkr.read_bytes()).hexdigest()
        monker_mismatch = subprocess.run(
            [str(tool), "--monker-tree", str(monker_tree), "--monker-mkr",
             str(monker_mkr), "--tree-sha256", source_hash, "--mkr-sha256",
             mkr_hash],
            check=False,
            capture_output=True,
            text=True,
        )
        assert monker_mismatch.returncode != 0
        assert "SHA-256 mismatch" in monker_mismatch.stderr
        monker_unpaired = subprocess.run(
            [str(tool), "--monker-tree", str(monker_tree), "--monker-mkr",
             str(monker_mkr), "--tree-sha256", tree_hash],
            check=False,
            capture_output=True,
            text=True,
        )
        assert monker_unpaired.returncode == 2, (
            "Monker source hash expectations must be supplied as a pair"
        )

        missing_solution = root / "missing_strategy.pe_sol"
        write_solution(missing_solution, include_missing_strategy=True)
        metadata.write_text(
            prefix
            + f"1,flop,AsKd2c,1.0,AsKd2c,,fold|call,{context}\n"
            + f"2,flop,AsKd2c,1.0,AsKd2c,,call|fold,{context}\n",
            encoding="utf-8",
        )
        report = run_report(tool, missing_solution, metadata, output)
        assert len(report["groups"]) == 1
        missing_group = report["groups"][0]
        assert missing_group["strategy_rows_expected"] == 2
        assert missing_group["strategy_rows_available"] == 1
        assert missing_group["missing_strategy_rows"] == 1
        assert missing_group["weight"] == 1
        assert missing_group["action_frequency"] == [0, 1]
        assert missing_group["conditional_ev_coverage"]["coverage_rate"] == 0

        metadata.write_text(
            prefix
            + f"1,flop,AsKd2c,1.0,AsKd2c,,fold|call,{context}\n"
            + f"2,flop,AsKd2c,1.0,AsKd2c,,fold|bet:0.5pot,{context}\n",
            encoding="utf-8",
        )
        report = run_report(tool, solution, metadata, output)
        assert len(report["groups"]) == 2, "CALL and BET vocabularies must remain separate"

        metadata.write_text(
            prefix
            + "1,flop,AsKd2c,1.0,AsKd2c,,fold|call,sha256:rfi,sha256:policy,sha256:tree\n"
            + "2,flop,AsKd2c,1.0,AsKd2c,,fold|call,sha256:limp1,sha256:policy,sha256:tree\n",
            encoding="utf-8",
        )
        report = run_report(tool, solution, metadata, output)
        assert len(report["groups"]) == 2, "different decision histories must stay separate"

        metadata.write_text(
            "key,street,board,weight\n"
            "1,flop,AsKd2c,1.0\n"
            "2,flop,AsKd2c,1.0\n",
            encoding="utf-8",
        )
        report = run_report(tool, solution, metadata, output)
        assert len(report["groups"]) == 2, "legacy rows without context must not merge"
        assert all(not group["action_semantics_known"] for group in report["groups"])
        assert all(group["context_identity_status"] == "incomplete" for group in report["groups"])
        assert all(group["strategy_rows_expected"] == 1 for group in report["groups"])
        assert all(group["strategy_rows_available"] == 1 for group in report["groups"])

        metadata.write_text(
            prefix
            + f"1,flop,AsKd2c,1.0,AsKd2c,,fold|fold,{context}\n"
            + f"2,flop,AsKd2c,1.0,AsKd2c,,call|fold,{context}\n",
            encoding="utf-8",
        )
        failed = subprocess.run(
            [str(tool), "--solution", str(solution), "--metadata", str(metadata)],
            capture_output=True,
            text=True,
        )
        assert failed.returncode != 0, "ambiguous duplicate action labels must fail closed"

        invalid_metadata_rows = (
            "not-a-key,flop,AsKd2c,1.0\n",
            "1,flop,AsKd2c,1.0,,,,,context with spaces,policy,tree\n",
            f"1,{'f' * 40},AsKd2c,1.0\n",
        )
        for invalid_row in invalid_metadata_rows:
            metadata.write_text(prefix + invalid_row, encoding="utf-8")
            failed = subprocess.run(
                [str(tool), "--solution", str(solution), "--metadata", str(metadata)],
                capture_output=True,
                text=True,
            )
            assert failed.returncode != 0, "malformed or lossy metadata must fail closed"
        metadata.write_text(
            "key,street,board,weight\n"
            "1,flop,AsKd2c,1.0\n"
            "1,turn,AsKd2c3d,1.0\n",
            encoding="utf-8",
        )
        failed = subprocess.run(
            [str(tool), "--solution", str(solution), "--metadata", str(metadata)],
            capture_output=True,
            text=True,
        )
        assert failed.returncode != 0, "duplicate infoset metadata must fail closed"

        contexts = root / "contexts.csv"
        context_id, tree_hash, policy_hash, legal_actions_hash = write_contexts(
            contexts,
            "sha256:" + hashlib.sha256(solution.read_bytes()).hexdigest(),
        )
        metadata.write_text(
            prefix
            + f"1,flop,AsKd2c,1.0,AsKd2c,,fold|call,{context_id},{policy_hash},{tree_hash}\n"
            + f"2,flop,AsKd2c,1.0,AsKd2c,,call|fold,{context_id},{policy_hash},{tree_hash}\n",
            encoding="utf-8",
        )
        report = run_report(tool, solution, metadata, output, contexts)
        assert len(report["groups"]) == 1
        group = report["groups"][0]
        assert group["context_identity_status"] == "complete_references_unverified"
        assert group["decision_context"]["schema"] == "pe-strategy-context/v1"
        assert group["decision_context"]["decision_context_hash"] == context_id
        assert group["decision_context"]["acting_seat"] == 0
        assert group["decision_context"]["seat_count"] == 2
        assert group["decision_context"]["board_mask"] == "0x0000000000000007"
        assert group["decision_context"]["hashes"]["game_tree"] == tree_hash
        assert group["decision_context"]["hashes"]["frozen_policy"] == policy_hash

        ev_evidence = root / "conditional-ev.tsv"
        ev_source = root / "ev-source.bin"
        ev_source.write_bytes(b"bounded conditional EV fixture")
        ev_provenance_hash = "sha256:" + hashlib.sha256(ev_source.read_bytes()).hexdigest()
        write_ev_evidence(
            ev_evidence, solution, context_id, policy_hash, legal_actions_hash,
            ev_provenance_hash
        )
        ev_report = run_report(
            tool, solution, metadata, output, contexts,
            ev_evidence=ev_evidence, ev_source=ev_source
        )
        assert ev_report["schema"] == "pe-solution-report/v8"
        assert len(ev_report["groups"]) == 1
        ev_group = ev_report["groups"][0]
        assert ev_report["source_artifacts"]["conditional_ev_evidence_sha256"] == (
            "sha256:" + hashlib.sha256(ev_evidence.read_bytes()).hexdigest()
        )
        assert ev_group["conditional_action_ev_available"] is True
        assert ev_group["conditional_ev_coverage"] == {
            "strategy_rows_expected": 2,
            "strategy_rows_available": 2,
            "rows_with_conditional_ev": 2,
            "coverage_rate": 1,
            "rows_with_ev_uncertainty": 1,
            "status": "complete_sidecar_coverage",
        }
        assert ev_group["conditional_action_ev_summary"] == {
            "units": "bb",
            "provenance_sha256": ev_provenance_hash,
            "provenance_status": "source_digest_verified",
            "ev_tolerance": 0.01,
            "uncertainty_multiplier": 1.96,
            "infosets": 2,
            "policy_ev_mean": 2.5,
            "best_action_ev_mean": 7.5,
            "local_policy_regret_mean": 5,
            "weight_basis": "one_per_included_infoset",
            "scope": "local_frozen_policy_decisions",
        }

        partial_evidence = root / "partial-conditional-ev.tsv"
        partial_evidence.write_text(
            "\n".join(ev_evidence.read_text(encoding="utf-8").splitlines()[:-1])
            + "\n",
            encoding="utf-8",
        )
        partial_report = run_report(
            tool, solution, metadata, output, contexts,
            ev_evidence=partial_evidence, ev_source=ev_source
        )
        partial_group = partial_report["groups"][0]
        assert partial_group["conditional_ev_coverage"]["coverage_rate"] == 0.5
        assert partial_group["conditional_ev_coverage"]["status"] == (
            "partial_sidecar_coverage"
        )
        assert partial_group["conditional_action_ev_summary"][
            "local_policy_regret_mean"
        ] == 10

        bad_source = root / "changed-ev-source.bin"
        bad_source.write_bytes(b"not the source recorded in evidence")
        rejected = subprocess.run(
            [str(tool), "--solution", str(solution), "--metadata", str(metadata),
             "--contexts", str(contexts), "--ev-evidence", str(ev_evidence),
             "--ev-source", str(bad_source)],
            capture_output=True,
            text=True,
        )
        assert rejected.returncode != 0, "EV source digest mismatch must fail closed"

        # A same-length but semantically different action order must not attach
        # EVs to the wrong strategy probabilities.
        wrong_actions = root / "wrong-actions.tsv"
        wrong_actions.write_text(
            ev_evidence.read_text(encoding="utf-8").replace(
                "fold|call\t0|10", "call|fold\t0|10", 1
            ),
            encoding="utf-8",
        )
        rejected = subprocess.run(
            [str(tool), "--solution", str(solution), "--metadata", str(metadata),
             "--contexts", str(contexts), "--ev-evidence", str(wrong_actions)],
            capture_output=True,
            text=True,
        )
        assert rejected.returncode != 0

        # Matching the action order is insufficient when the declared action
        # set itself differs from the frozen context.
        wrong_action_identity = root / "wrong-action-identity.tsv"
        wrong_action_identity.write_text(
            ev_evidence.read_text(encoding="utf-8").replace(
                "fold|call\t0|10", "fold|check\t0|10", 1
            ),
            encoding="utf-8",
        )
        rejected = subprocess.run(
            [str(tool), "--solution", str(solution), "--metadata", str(metadata),
             "--contexts", str(contexts), "--ev-evidence",
             str(wrong_action_identity)],
            capture_output=True,
            text=True,
        )
        assert rejected.returncode != 0

        analysis_rows_path = root / "analysis-rows.jsonl"
        export = run_analysis_export(
            tool, solution, metadata, contexts, context_id, analysis_rows_path
        )
        assert export.returncode == 0, export.stderr
        analysis_rows = [
            json.loads(line)
            for line in analysis_rows_path.read_text(encoding="utf-8").splitlines()
        ]
        assert len(analysis_rows) == 2
        for ordinal, row in enumerate(analysis_rows):
            assert row["schema"] == "pe-strategy-analysis-row/v1"
            assert row["decision_context"]["decision_context_hash"] == context_id
            assert row["context_identity_status"] == "complete_references_unverified"
            assert "context_artifact_manifest_sha256" not in row
            assert row["source_sha256"] == computed_hash
            assert row["hand_mapping"] == "abstraction_key"
            assert row["hand_mapping_sha256"] == computed_hash
            assert row["hand_id"] in {"0x0000000000000001", "0x0000000000000002"}
            assert row["ordinal"] == ordinal
            assert row["weight_kind"] == "unit_fallback_unverified"
            assert row["weight_semantics_status"] == "synthetic_unverified_fallback"
            assert row["weight_provenance_sha256"] == computed_hash
            assert row["reach_weight"] == 1
            assert row["conditional_action_ev_available"] is False
            assert row["conditional_action_ev_status"] == "not_provided_for_row"
            expected_action = "fold" if row["hand_id"].endswith("1") else "call"
            expected_probabilities = {
                "call": [
                    {"action": "call", "probability": 1},
                    {"action": "fold", "probability": 0},
                ],
                "fold": [
                    {"action": "call", "probability": 0},
                    {"action": "fold", "probability": 1},
                ],
            }
            assert row["action_probabilities"] == expected_probabilities[expected_action]

        metadata.write_text(
            prefix
            + f"1,flop,AsKd2c,2.5,AsKd2c,,fold|call,{context_id},{policy_hash},{tree_hash}\n"
            + f"2,flop,AsKd2c,0.0,AsKd2c,,call|fold,{context_id},{policy_hash},{tree_hash}\n",
            encoding="utf-8",
        )
        weighted_rows_path = root / "analysis-reach-rows.jsonl"
        weighted_export = run_analysis_export(
            tool, solution, metadata, contexts, context_id,
            weighted_rows_path, "realization_reach"
        )
        assert weighted_export.returncode == 0, weighted_export.stderr
        weighted_rows = [
            json.loads(line)
            for line in weighted_rows_path.read_text(encoding="utf-8").splitlines()
        ]
        metadata_hash = "sha256:" + hashlib.sha256(metadata.read_bytes()).hexdigest()
        assert [row["reach_weight"] for row in weighted_rows] == [2.5, 0.0]
        assert all(row["weight_kind"] == "realization_reach" for row in weighted_rows)
        assert all(row["weight_semantics_status"] == "caller_declared_unverified"
                   for row in weighted_rows)
        assert all(row["weight_provenance_sha256"] == metadata_hash
                   for row in weighted_rows)

        mismatched_actions = root / "analysis-mismatched-actions.jsonl"
        metadata.write_text(
            prefix
            + f"1,flop,AsKd2c,1.0,AsKd2c,,fold|call,{context_id},{policy_hash},{tree_hash}\n"
            + f"2,flop,AsKd2c,1.0,AsKd2c,,fold|bet:0.5pot,{context_id},{policy_hash},{tree_hash}\n",
            encoding="utf-8",
        )
        failed = run_analysis_export(
            tool, solution, metadata, contexts, context_id, mismatched_actions
        )
        assert failed.returncode != 0, "one context cannot mix action vocabularies"
        assert not mismatched_actions.exists(), "invalid export must not leave partial JSONL"

        missing_strategy = root / "analysis-missing-strategy.pe_sol"
        write_solution(missing_strategy, include_missing_strategy=True)
        metadata.write_text(
            prefix
            + f"1,flop,AsKd2c,1.0,AsKd2c,,fold|call,{context_id},{policy_hash},{tree_hash}\n"
            + f"2,flop,AsKd2c,1.0,AsKd2c,,call|fold,{context_id},{policy_hash},{tree_hash}\n",
            encoding="utf-8",
        )
        missing_rows_path = root / "analysis-missing-rows.jsonl"
        failed = run_analysis_export(
            tool, missing_strategy, metadata, contexts, context_id, missing_rows_path
        )
        assert failed.returncode != 0, "missing source strategy rows must fail export"
        assert not missing_rows_path.exists(), "failed export must not leave partial JSONL"

        metadata.write_text(
            prefix
            + f"1,flop,AsKd2c,1.0,AsKd2c,,fold|call,{context_id},{policy_hash},sha256:{'ff' * 32}\n"
            + f"2,flop,AsKd2c,1.0,AsKd2c,,call|fold,{context_id},{policy_hash},{tree_hash}\n",
            encoding="utf-8",
        )
        failed = subprocess.run(
            [
                str(tool),
                "--solution",
                str(solution),
                "--metadata",
                str(metadata),
                "--contexts",
                str(contexts),
            ],
            capture_output=True,
            text=True,
        )
        assert failed.returncode != 0, "sidecar/tree hash mismatch must fail closed"

        metadata.write_text(
            prefix
            + f"1,flop,AsKd2c,1.0,AsKd2c,,,{context_id},{policy_hash},{tree_hash}\n"
            + f"2,flop,AsKd2c,1.0,AsKd2c,,,{context_id},{policy_hash},{tree_hash}\n",
            encoding="utf-8",
        )
        failed = subprocess.run(
            [
                str(tool),
                "--solution",
                str(solution),
                "--metadata",
                str(metadata),
                "--contexts",
                str(contexts),
            ],
            capture_output=True,
            text=True,
        )
        assert failed.returncode != 0, "complete contexts require explicit legal action descriptors"

        # Trainer action labels come only from a native solution with a full,
        # hash-verified context manifest. Source action order must be preserved.
        trainer_contexts = root / "trainer_contexts.csv"
        trainer_artifacts = root / "trainer_context_artifacts.tsv"
        trainer_metadata = root / "trainer_metadata.csv"
        trainer_labels = root / "trainer_labels.csv"
        context_id, tree_hash, policy_hash = write_verified_contexts(
            root, solution, trainer_contexts, trainer_artifacts
        )
        trainer_metadata.write_text(
            prefix
            + f"1,flop,AsKd2c,1.0,AsKd2c,,fold|call,{context_id},{policy_hash},{tree_hash}\n"
            + f"2,flop,AsKd2c,1.0,AsKd2c,,call|fold,{context_id},{policy_hash},{tree_hash}\n",
            encoding="utf-8",
        )
        exported = subprocess.run(
            [str(tool), "--solution", str(solution), "--metadata", str(trainer_metadata),
             "--contexts", str(trainer_contexts), "--context-artifacts", str(trainer_artifacts),
             "--trainer-labels", str(trainer_labels)],
            check=False,
            capture_output=True,
            text=True,
        )
        assert exported.returncode == 0, exported.stderr
        assert trainer_labels.read_text(encoding="utf-8").splitlines() == [
            "key,street,board,action,label,next_key,decision_context_hash",
            f"0x0000000000000001,flop,AsKd2c,0,fold,-,{context_id}",
            f"0x0000000000000001,flop,AsKd2c,1,call,-,{context_id}",
            f"0x0000000000000002,flop,AsKd2c,0,call,-,{context_id}",
            f"0x0000000000000002,flop,AsKd2c,1,fold,-,{context_id}",
        ]
        if trainer is not None:
            # Exercise the native source -> verified labels -> EV sidecar ->
            # trainer path. The EV values are synthetic here; this verifies
            # that the report's per-infoset action order/context identity is
            # the same contract the economic scorer validates.
            ev_source = root / "trainer_ev_source.json"
            ev_source.write_text(
                '{"schema":"trainer-integration-source/v1"}\n',
                encoding="utf-8",
            )
            ev_source_hash = hashlib.sha256(ev_source.read_bytes()).hexdigest()
            solution_hash = hashlib.sha256(solution.read_bytes()).hexdigest()
            evidence = root / "trainer_ev_evidence.tsv"
            rows = (
                ("0x0000000000000001", "fold|call"),
                ("0x0000000000000002", "call|fold"),
            )
            evidence_lines = [
                "pe-trainer-ev-evidence/v1",
                f"solution_sha256\tsha256:{solution_hash}",
                "units\tbb",
                f"ev_provenance_sha256\tsha256:{ev_source_hash}",
                "ev_tolerance\t0.01",
                "uncertainty_multiplier\t1.96",
                "columns\trow\tinfoset_key\tdecision_context_hash\tfrozen_policy_hash\tlegal_actions_hash\taction_descriptors\tconditional_action_ev\taction_ev_standard_error",
            ]
            for key, descriptors in rows:
                legal_hash = hashlib.sha256(descriptors.encode("utf-8")).hexdigest()
                evidence_lines.append(
                    f"row\t{key}\t{context_id}\t{policy_hash}"
                    f"\tsha256:{legal_hash}\t{descriptors}\t0|0\t-"
                )
            evidence.write_text("\n".join(evidence_lines) + "\n", encoding="utf-8")
            trainer_answers = root / "trainer_answers.txt"
            trainer_answers.write_text("0\n", encoding="utf-8")
            trainer_session = root / "trainer_session.json"
            trained = subprocess.run(
                [
                    str(trainer),
                    "--solution", str(solution),
                    "--rounds", "1",
                    "--seed", "123",
                    "--scoring-mode", "economic",
                    "--labels", str(trainer_labels),
                    "--ev-evidence", str(evidence),
                    "--ev-source", str(ev_source),
                    "--session-json", str(trainer_session),
                ],
                input=trainer_answers.read_text(encoding="utf-8"),
                check=False,
                capture_output=True,
                text=True,
            )
            assert trained.returncode == 0, trained.stderr
            session = json.loads(trainer_session.read_text(encoding="utf-8"))
            assert session["scoring_mode"] == "economic"
            assert session["ev_evidence"]["ev_source_digest_verified"] is True
            assert session["ev_evidence"]["rows_loaded"] == 2
            assert session["economic_scoring"]["conditional_ev_decisions"] == 1
        missing_manifest = root / "trainer_labels_missing_manifest.csv"
        rejected = subprocess.run(
            [str(tool), "--solution", str(solution), "--metadata", str(trainer_metadata),
             "--contexts", str(trainer_contexts), "--trainer-labels", str(missing_manifest)],
            check=False,
            capture_output=True,
            text=True,
        )
        assert rejected.returncode != 0 and not missing_manifest.exists()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
