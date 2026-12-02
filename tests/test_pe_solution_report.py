#!/usr/bin/env python3
"""CLI regression cases for semantic action aggregation in pe-solution-report."""

from __future__ import annotations

import argparse
import json
import struct
import subprocess
import tempfile
from pathlib import Path


def write_solution(path: Path) -> None:
    rows = ((1, (65535, 0)), (2, (65535, 0)))
    with path.open("wb") as solution:
        solution.write(struct.pack("<8sIIQQ", b"PESOL001", 1, 0, len(rows), 0))
        for key, probabilities in rows:
            solution.write(struct.pack("<QI", key, len(probabilities)))
            solution.write(struct.pack("<HH", *probabilities))


def run_report(tool: Path, solution: Path, metadata: Path, output: Path) -> dict:
    subprocess.run(
        [
            str(tool),
            "--solution",
            str(solution),
            "--metadata",
            str(metadata),
            "--json",
            str(output),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(output.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tool", type=Path, required=True)
    args = parser.parse_args()
    tool = args.tool.resolve()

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
        assert report["schema"] == "pe-solution-report/v3"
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
        assert group["conditional_action_ev_available"] is False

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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
