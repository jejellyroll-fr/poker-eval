import argparse
import random
import tempfile
import unittest
from pathlib import Path

import numpy as np
import torch

from research.discounted_deep_cfr.reproduce_plo4 import execute


class DiscountedPlo4Test(unittest.TestCase):
    def test_variants_restore_and_match_oracle(self):
        fixture = Path(__file__).resolve().parents[1] / "sequence_form" / "fixtures" / "weighted_plo4_showdown_v1.json"
        torch.set_num_threads(1)
        for variant in ("discounted", "predictive"):
            random.seed(2)
            np.random.seed(2)
            torch.manual_seed(2)
            with tempfile.TemporaryDirectory() as output:
                args = argparse.Namespace(fixture=str(fixture), street="river", variant=variant, baseline="learned",
                                          variance_check=True, iterations=3, traversals=5, train_steps=2,
                                          value_steps=2, average_steps=5, batch_size=4, capacity=1000,
                                          hidden_size=16, learning_rate=0.001, epsilon=0.2, alpha=2.0, gamma=2.0,
                                          seed=2, max_nodes=200000, max_flow_cells=10000000, output=Path(output))
                report = execute(args)
                self.assertTrue(report["checkpoint_policy_verified"])
                self.assertAlmostEqual(report["exploitability"],
                                       report["sequence_form_check"]["sequence_form_exploitability"], places=6)
                self.assertIsNotNone(report["root_estimator_moments"])


if __name__ == "__main__":
    unittest.main()
