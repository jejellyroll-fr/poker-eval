import argparse
import random
import tempfile
import unittest
from pathlib import Path

import numpy as np
import torch

from research.deep_cfr.reproduce_plo4 import run


class DeepCfrPlo4Test(unittest.TestCase):
    def test_checkpoint_and_independent_oracle(self):
        random.seed(3)
        np.random.seed(3)
        torch.manual_seed(3)
        torch.set_num_threads(1)
        fixture = Path(__file__).resolve().parents[1] / "sequence_form" / "fixtures" / "weighted_plo4_showdown_v1.json"
        with tempfile.TemporaryDirectory() as temporary:
            args = argparse.Namespace(fixture=fixture, street="river", iterations=3, traversals=5,
                                      train_steps=2, batch_size=4, capacity=1000, hidden_size=16,
                                      learning_rate=0.001, seed=3, max_nodes=200000,
                                      max_flow_cells=10000000, output=Path(temporary))
            result = run(args)
            self.assertTrue(result["checkpoint_policy_verified"])
            self.assertAlmostEqual(result["exploitability"],
                                   result["sequence_form_check"]["sequence_form_exploitability"], places=6)
            self.assertGreater(result["policy_forward_calls"], 0)
            self.assertTrue((Path(temporary) / "policy.json").is_file())


if __name__ == "__main__":
    unittest.main()
