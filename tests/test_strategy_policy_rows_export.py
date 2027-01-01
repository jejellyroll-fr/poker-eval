#!/usr/bin/env python3
"""Check resolved strategy rules preserve source and candidate policy rows."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile


def main() -> int:
    if len(sys.argv) != 4:
        raise SystemExit("usage: test_strategy_policy_rows_export.py TOOL CONTEXT_CSV ROWS_CSV")
    tool, context, rows = (Path(value).resolve() for value in sys.argv[1:])
    with tempfile.TemporaryDirectory(prefix="pe-strategy-policy-rows-") as temporary:
        output = Path(temporary) / "policy-rows.jsonl"
        completed = subprocess.run(
            [str(tool), "--context-csv", str(context), "--rows-csv", str(rows),
             "--feature-dimensions", "0x700", "--max-criteria", "2",
             "--max-candidates", "1000", "--max-rules", "16", "--mode",
             "dominant", "--conditional-ev-provenance",
             "sha256:0000000000000000000000000000000000000000000000000000000000000042",
             "--policy-rows-jsonl", str(output)],
            capture_output=True, text=True, check=False, timeout=30)
        if completed.returncode != 0:
            raise AssertionError(f"rule report failed: {completed.stderr}")
        report = json.loads(completed.stdout)
        assert report["schema"] == "pe-strategy-rules/v1"
        assert report["complete"] is True
        lines = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
        assert lines[0]["schema"] == "pe-strategy-policy-rows/v1"
        assert lines[0]["row_count"] == len(lines) - 1 == 3
        assert lines[0]["source_rows_sha256"] == report["source_rows_sha256"]
        for ordinal, row in enumerate(lines[1:]):
            assert row["schema"] == "pe-strategy-policy-row/v1"
            assert row["ordinal"] == ordinal
            assert row["decision_context_hash"] == lines[0]["decision_context_hash"]
            assert row["source_rows_sha256"] == lines[0]["source_rows_sha256"]
            assert abs(sum(row["source_action_probabilities"]) - 1.0) < 1e-12
            assert abs(sum(row["candidate_action_probabilities"]) - 1.0) < 1e-12
            assert len(row["conditional_action_ev"]) == lines[0]["action_count"]
    print("test_strategy_policy_rows_export: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
