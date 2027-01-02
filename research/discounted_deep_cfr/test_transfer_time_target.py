"""Checks for bounded PLO4 transfer target reports."""
import copy
import gzip
import json
import os
import subprocess  # nosec B404
import sys
import tempfile
import unittest
from pathlib import Path

from research.discounted_deep_cfr.transfer_time_target import (
    audit_run, summarize, target_summary,
)
from research.discounted_deep_cfr.transfer_plo4 import load_manifest

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "research/sequence_form/fixtures/plo4_transfer_v1.json"
SCRIPT = ROOT / "research/discounted_deep_cfr/transfer_time_target.py"


class TransferTargetTests(unittest.TestCase):
    def test_crossings_preserve_censoring_and_first_observation(self):
        points = [{"iteration": i, "solve_seconds": float(i),
                   "splits": {"a": {"pot_fraction": q, "certified_seconds": i + 1}}}
                  for i, q in ((1, 0.3), (2, 0.1), (3, 0.2))]
        result = target_summary(points, [0.1, 0.01])
        self.assertEqual(result["a"]["0.1"]["iteration"], 2)
        self.assertEqual(result["a"]["0.01"]["status"], "censored")
        self.assertIsNone(result["a"]["0.01"]["certified_seconds"])

    def test_worker_and_independent_audit(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "run.json.gz"
            env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
            subprocess.run(  # nosec B603  # nosemgrep
                [sys.executable, str(SCRIPT), "--worker", "--fixture", str(FIXTURE),
                 "--output", str(path), "--iterations", "2", "--traversals", "4",
                 "--checkpoints", "1", "2"], check=True, env=env,
            )
            with gzip.open(path, "rt") as f:
                report = json.load(f)
            manifest, identity = load_manifest(FIXTURE)
            audit_run(report, manifest, identity)
            self.assertEqual(len(report["checkpoints"]), 2)
            self.assertGreater(report["checkpoints"][0]["training_profile"]["model_parameter_count"], 0)
            with self.assertRaisesRegex(ValueError, "requested checkpoint schedule"):
                audit_run(report, manifest, identity, [1, 3])
            altered = copy.deepcopy(report)
            altered["checkpoints"][0]["source_export_seconds"] += 1
            with self.assertRaisesRegex(ValueError, "solve timing"):
                audit_run(altered, manifest, identity)
            altered = copy.deepcopy(report)
            next(iter(altered["checkpoints"][0]["splits"].values()))["certified_seconds"] += 1
            with self.assertRaisesRegex(ValueError, "certified timing"):
                audit_run(altered, manifest, identity)
            altered = copy.deepcopy(report)
            split = next(iter(altered["checkpoints"][0]["splits"].values()))
            split["policy_sha256"] = "invalid"
            with self.assertRaisesRegex(ValueError, "policy hash"):
                audit_run(altered, manifest, identity)
            altered = copy.deepcopy(report)
            altered["targets"]["source"]["0.1"]["status"] = "invalid"
            with self.assertRaisesRegex(ValueError, "target summary"):
                audit_run(altered, manifest, identity)
            group = summarize([report])["groups"][0]
            self.assertEqual(group["seeds"], [1])


if __name__ == "__main__":
    unittest.main()
