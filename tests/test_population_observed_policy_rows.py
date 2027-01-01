#!/usr/bin/env python3
"""Exercise the C-domain fit of aggregate counts against hand-conditional rows."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile


def input_text(counts: str = "80|20") -> str:
    return "\n".join((
        "pe-population-observed-policy-rows-input/v1",
        "context_sha256\tsha256:" + "1" * 64,
        "legal_actions_sha256\tsha256:" + "2" * 64,
        "opportunities\t120",
        "prior_per_action\t0.5",
        "confidence_level\t0.95",
        "action_ids\tfold|call",
        f"observed_counts\t{counts}",
        "row_count\t2",
        "row\thand-a\t0.5\t1\t1\t1|0\t1|0",
        "row\thand-b\t0.5\t1\t0.25\t0|1\t0|1",
        "",
    ))


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("usage: test_population_observed_policy_rows.py EVALUATOR")
    evaluator = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="pe-pop-observed-rows-test-") as temporary:
        input_path = Path(temporary) / "fit.tsv"
        input_path.write_text(input_text(), encoding="utf-8")
        completed = subprocess.run([str(evaluator), str(input_path)], capture_output=True,
                                   check=False, text=True, timeout=30)
        assert completed.returncode == 0, completed.stderr
        report = json.loads(completed.stdout)
        assert report["schema"] == "pe-population-observed-policy-rows-result/v1"
        assert report["action_ids"] == ["fold", "call"]
        assert report["opportunities"] == 120 and report["observed"] == 100
        assert abs(report["observation_coverage"] - 100 / 120) < 1e-12
        assert report["baseline_predicted"] == [0.5, 0.5]
        assert abs(report["candidate_predicted"][0] - 0.8) < 1e-12
        assert abs(report["candidate_absolute_frequency_gap"][0]) < 1e-12
        assert abs(report["baseline_absolute_frequency_gap"][0] - 0.3) < 1e-12
        assert report["candidate_brier_score"] < report["baseline_brier_score"]

        input_path.write_text(input_text("90|40"), encoding="utf-8")
        invalid = subprocess.run([str(evaluator), str(input_path)], capture_output=True,
                                 check=False, text=True, timeout=30)
        assert invalid.returncode != 0, "action counts above opportunities must fail closed"
    print("test_population_observed_policy_rows: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
