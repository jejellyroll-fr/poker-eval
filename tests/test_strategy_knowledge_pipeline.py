#!/usr/bin/env python3
"""Exercise native solver knowledge and resolved root-impact adapters."""

from __future__ import annotations

import argparse
from contextlib import redirect_stderr
import csv
import hashlib
import io
import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from test_pe_solution_report import write_ev_evidence, write_verified_contexts


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--solution-report", type=Path, required=True)
    parser.add_argument("--rules-tool", type=Path, required=True)
    parser.add_argument("--population-evaluator", type=Path, required=True)
    parser.add_argument("--frequency-evaluator", type=Path, required=True)
    parser.add_argument("--repo-root", type=Path, required=True)
    args = parser.parse_args()
    repo_root = args.repo_root.resolve()
    sys.path.insert(0, str(repo_root))
    from research.strategy_knowledge.cli import main as knowledge_main

    with tempfile.TemporaryDirectory(prefix="pe-strategy-knowledge-pipeline-") as temporary:
        root = Path(temporary)
        solution = root / "source.pe_sol"
        with solution.open("wb") as stream:
            stream.write(struct.pack("<8sIIQQ", b"PESOL001", 1, 0, 2, 0))
            stream.write(struct.pack("<QIHH", 1, 2, 32768, 32767))
            stream.write(struct.pack("<QIHH", 2, 2, 65535, 0))

        contexts = root / "contexts.csv"
        artifacts = root / "context-artifacts.tsv"
        context_hash, tree_hash, policy_hash = write_verified_contexts(
            root, solution, contexts, artifacts
        )
        context_lines = contexts.read_text(encoding="utf-8").splitlines()
        context_columns = context_lines[1].split(",")
        context_values = context_lines[2].split(",")
        context_values[context_columns.index("variant_id")] = "4"
        contexts.write_text(
            "\n".join(context_lines[:2] + [",".join(context_values)]) + "\n",
            encoding="utf-8",
        )

        metadata = root / "metadata.csv"
        prefix = (
            "key,street,board,weight,flop,runout,actions,context_id,"
            "policy_hash,tree_hash\n"
        )
        metadata.write_text(
            prefix
            + f"1,flop,AsKd2c,1.0,AsKd2c,,fold|call,{context_hash},"
              f"{policy_hash},{tree_hash}\n"
            + f"2,flop,AsKd2c,1.0,AsKd2c,,call|fold,{context_hash},"
              f"{policy_hash},{tree_hash}\n",
            encoding="utf-8",
        )

        ev_source = root / "ev-source.bin"
        ev_source.write_bytes(b"bounded offline EV fixture")
        ev_hash = "sha256:" + hashlib.sha256(ev_source.read_bytes()).hexdigest()
        legal_actions_hash = "sha256:" + hashlib.sha256(b"legal_actions").hexdigest()
        ev_evidence = root / "ev-evidence.tsv"
        write_ev_evidence(
            ev_evidence, solution, context_hash, policy_hash,
            legal_actions_hash, ev_hash,
        )
        source_hash = "sha256:" + hashlib.sha256(solution.read_bytes()).hexdigest()
        range_hash = "sha256:" + hashlib.sha256(b"range_provenance").hexdigest()
        chance_hash = "sha256:" + hashlib.sha256(b"chance_provenance").hexdigest()
        reach_game = root / "reach-game.tsv"
        reach_game.write_text(
            "pe-external-game/v2\n"
            "players=2\nroot=0\n"
            f"source_sha256={source_hash}\n"
            f"tree_sha256={tree_hash}\n"
            f"range_provenance_sha256={range_hash}\n"
            f"chance_provenance_sha256={chance_hash}\n"
            "hand_card_count=4\n"
            "nodes=9\n"
            f"node\t0\tdecision\t1\t0\t{context_hash}\t{context_hash}"
            "\tfold|call\t1,2\t0xf00\n"
            "node\t1\tterminal\n"
            "node\t2\tchance\t0.25|0.75\t3,4\n"
            f"node\t3\tdecision\t2\t0\t{context_hash}\t{context_hash}"
            "\tcall|fold\t5,6\t0xf000\n"
            f"node\t4\tdecision\t2\t0\t{context_hash}\t{context_hash}"
            "\tcall|fold\t7,8\t0xf000\n"
            "node\t5\tterminal\nnode\t6\tterminal\n"
            "node\t7\tterminal\nnode\t8\tterminal\n",
            encoding="utf-8",
        )

        source_report = root / "source-report.json"
        analysis_rows = root / "analysis-rows.jsonl"
        result = subprocess.run(
            [
                str(args.solution_report), "--solution", str(solution),
                "--metadata", str(metadata), "--contexts", str(contexts),
                "--context-artifacts", str(artifacts), "--reach-game", str(reach_game),
                "--ev-evidence", str(ev_evidence), "--ev-source", str(ev_source),
                "--analysis-context", context_hash, "--analysis-jsonl", str(analysis_rows),
                "--json", str(source_report),
            ],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        report = json.loads(source_report.read_text(encoding="utf-8"))
        assert report["schema"] == "pe-solution-report/v10"
        assert report["strategy_analysis"]["coverage"]["rows_read"] == 2
        exported_rows = [
            json.loads(line)
            for line in analysis_rows.read_text(encoding="utf-8").splitlines()
        ]
        assert [row["hand_mapping"] for row in exported_rows] == [
            "concrete_mask", "concrete_mask"
        ]
        assert [row["hand_card_count"] for row in exported_rows] == [4, 4]

        rule_rows_path = root / "rule-rows.csv"
        with rule_rows_path.open("w", encoding="utf-8", newline="") as stream:
            stream.write(
                "schema,pe-strategy-rule-rows/v1\n"
                "hand_mask,reach_weight,action_probabilities,conditional_action_ev\n"
            )
            writer = csv.writer(stream, lineterminator="\n")
            for row in exported_rows:
                vector = row["action_probabilities"]
                probabilities = "|".join(str(item["probability"]) for item in vector)
                evs = "|".join(str(item["conditional_action_ev"]) for item in vector)
                writer.writerow((row["hand_id"], row["reach_weight"], probabilities, evs))

        rule_report = root / "rule-report.json"
        resolved_rows = root / "resolved-policy-rows.jsonl"
        result = subprocess.run(
            [
                str(args.rules_tool), "--context-csv", str(contexts),
                "--rows-csv", str(rule_rows_path),
                "--conditional-ev-provenance", ev_hash,
                "--feature-dimensions", "0x700", "--max-criteria", "2",
                "--max-candidates", "1000", "--max-rules", "16",
                "--mode", "dominant", "--json", str(rule_report),
                "--policy-rows-jsonl", str(resolved_rows),
            ],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        assert json.loads(rule_report.read_text(encoding="utf-8"))["status"] == "complete"

        from research.population_calibration.native_root_policy_campaign import (
            run_native_campaign,
        )
        from research.population_calibration.root_policy_rows import CampaignError
        from research.population_calibration.validate_observations import context_hash

        population_observations = root / "population-observations.json"
        observation_context = {
            "variant": "plo4", "stakes_bb": 100.0, "rake_pct": 0.0,
            "rake_cap_bb": 0.0, "table_size": exported_rows[0]["decision_context"]["seat_count"],
            "actor_position": "BTN", "ordered_history": [],
        }
        observation = {
            "context": observation_context,
            "context_sha256": context_hash(observation_context),
            "solver_decision_context_sha256": exported_rows[0]["decision_context"][
                "decision_context_hash"],
            "opportunity_definition": "actor reached the exact native decision context",
            "opportunities": 120,
            "legal_actions": [
                {"id": "call", "solver_descriptor": "call",
                 "kind": "call", "size_bb": None},
                {"id": "fold", "solver_descriptor": "fold",
                 "kind": "fold", "size_bb": None},
            ],
            "observed_counts": {"fold": 20, "call": 80},
        }
        population_observations.write_text(json.dumps({
            "schema": "pe-population-observations/v1",
            "dataset_id": "native-observation-fixture",
            "source": {"kind": "synthetic", "reference": "test fixture",
                       "artifact_sha256": None},
            "sampling_window": {"start_utc": "2026-01-01T00:00:00Z",
                                "end_utc": "2026-01-02T00:00:00Z"},
            "selection": {"private_cards_observed": False, "showdown_only": False,
                          "censoring": "none in synthetic fixture",
                          "selection_bias_corrected": False},
            "uncertainty": {"method": "wilson-marginal-dirichlet-symmetric-v1",
                            "confidence_level": 0.95, "prior_per_action": 0.5},
            "observations": [observation],
        }), encoding="utf-8")

        impact = run_native_campaign(
            source_report, analysis_rows, rule_report, rule_rows_path,
            resolved_rows, args.population_evaluator,
            uncertainty_multiplier=1.0,
            observations_path=population_observations,
            observation_evaluator=args.frequency_evaluator)
        assert impact["schema"] == "pe-population-root-impact-rows-result/v1"
        assert impact["row_count"] == len(exported_rows)
        assert impact["scope"]["native_solver_evidence"] is True
        assert impact["scope"]["population_observation_denominator_present"] is True
        fit = impact["population_observation_fit"]
        assert fit["denominator_status"] == "count_consistent_in_digest_bound_input"
        assert fit["opportunities"] == 120
        assert fit["calibration"]["observed"] == 100
        assert abs(fit["calibration"]["observation_coverage"] - 100 / 120) < 1e-12
        assert fit["private_hand_policy_identified"] is False
        monker_report_data = json.loads(json.dumps(report))
        monker_report_data["source_artifacts"] = {
            "monker_tree_sha256": "sha256:" + "9" * 64,
            "monker_mkr_sha256": "sha256:" + "a" * 64,
        }
        monker_report_data["groups"] = [{
            "row_encoding_provenance": {
                "source_encoding": "byte_quantized",
                "decoder_version": 2,
            }
        }]
        monker_report_data["strategy_analysis"]["decoder_version"] = 2
        monker_rows = [
            dict(row, source_row_encoding="byte_quantized", decoder_version=2)
            for row in exported_rows
        ]
        monker_report = root / "monker-source-report.json"
        monker_analysis = root / "monker-analysis-rows.jsonl"

        def write_monker_fixture(report_data, row_data):
            monker_report.write_text(json.dumps(report_data), encoding="utf-8")
            monker_analysis.write_text(
                "".join(json.dumps(row) + "\n" for row in row_data),
                encoding="utf-8",
            )

        write_monker_fixture(monker_report_data, monker_rows)
        assert knowledge_main([
            "build-native", "--source-report", str(monker_report),
            "--analysis-rows", str(monker_analysis),
            "--rule-report", str(rule_report), "--rule-rows", str(rule_rows_path),
            "--feature-schema-revision", "plo4-v1", "--output",
            str(root / "monker-bundle.json"),
        ]) == 0
        monker_impact = run_native_campaign(
            monker_report, monker_analysis, rule_report, rule_rows_path,
            resolved_rows, args.population_evaluator, uncertainty_multiplier=1.0)
        assert monker_impact["schema"] == "pe-population-root-impact-rows-result/v1"

        stale_summary = json.loads(json.dumps(monker_report_data))
        stale_summary["strategy_analysis"].pop("decoder_version")
        write_monker_fixture(stale_summary, monker_rows)
        errors = io.StringIO()
        with redirect_stderr(errors):
            status = knowledge_main([
                "build-native", "--source-report", str(monker_report),
                "--analysis-rows", str(monker_analysis),
                "--rule-report", str(rule_report), "--rule-rows", str(rule_rows_path),
                "--feature-schema-revision", "plo4-v1", "--output",
                str(root / "stale-bundle.json"),
            ])
        assert status == 2
        assert "decoder_version: 2" in errors.getvalue()
        try:
            run_native_campaign(
                monker_report, monker_analysis, rule_report, rule_rows_path,
                resolved_rows, args.population_evaluator, uncertainty_multiplier=1.0)
        except CampaignError as error:
            assert "decoder_version: 2" in str(error)
        else:
            raise AssertionError("stale Monker summary must fail in the campaign")

        stale_rows = [dict(row) for row in monker_rows]
        stale_rows[0].pop("decoder_version")
        write_monker_fixture(monker_report_data, stale_rows)
        errors = io.StringIO()
        with redirect_stderr(errors):
            status = knowledge_main([
                "build-native", "--source-report", str(monker_report),
                "--analysis-rows", str(monker_analysis),
                "--rule-report", str(rule_report), "--rule-rows", str(rule_rows_path),
                "--feature-schema-revision", "plo4-v1", "--output",
                str(root / "stale-rows-bundle.json"),
            ])
        assert status == 2
        assert "decoder_version: 2" in errors.getvalue()
        try:
            run_native_campaign(
                monker_report, monker_analysis, rule_report, rule_rows_path,
                resolved_rows, args.population_evaluator, uncertainty_multiplier=1.0)
        except CampaignError as error:
            assert "decoder_version: 2" in str(error)
        else:
            raise AssertionError("stale Monker analysis rows must fail in the campaign")

        invalid_dataset = json.loads(population_observations.read_text(encoding="utf-8"))
        invalid_dataset["observations"][0]["solver_decision_context_sha256"] = (
            "sha256:" + "f" * 64
        )
        population_observations.write_text(json.dumps(invalid_dataset), encoding="utf-8")
        try:
            run_native_campaign(
                source_report, analysis_rows, rule_report, rule_rows_path,
                resolved_rows, args.population_evaluator, uncertainty_multiplier=1.0,
                observations_path=population_observations,
                observation_evaluator=args.frequency_evaluator)
        except CampaignError as error:
            assert "native decision context" in str(error)
        else:
            raise AssertionError("mismatched observation/native context binding must fail closed")

        bundle = root / "knowledge.json"
        assert knowledge_main([
            "build-native", "--source-report", str(source_report),
            "--analysis-rows", str(analysis_rows), "--rule-report", str(rule_report),
            "--rule-rows", str(rule_rows_path), "--feature-schema-revision", "plo4-v1",
            "--holdout-description", "bounded exact-reach PLO4 contract fixture",
            "--output", str(bundle),
        ]) == 0
        assert knowledge_main(["verify", "--bundle", str(bundle)]) == 0


if __name__ == "__main__":
    raise SystemExit(main())
