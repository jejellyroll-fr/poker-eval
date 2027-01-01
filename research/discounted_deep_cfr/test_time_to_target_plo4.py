import argparse
import copy
import hashlib
import json
import subprocess  # nosec B404  # nosemgrep
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import torch

from research.discounted_deep_cfr import reproduce
from research.discounted_deep_cfr.time_to_target_plo4 import first_targets
from research.sequence_form.plo_neural_game import PloNeuralGame
from plo_game import WeightedPloSubgame
from plo_reference import load_weighted_plo_fixture


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "research/discounted_deep_cfr/time_to_target_plo4.py"
FIXTURE = ROOT / "research/sequence_form/fixtures/weighted_plo4_showdown_v1.json"


class TimeToTargetTest(unittest.TestCase):
    def test_checkpoints_do_not_change_training(self):
        torch.set_num_threads(1)
        fixture = load_weighted_plo_fixture(FIXTURE)
        scenario = next(s for s in fixture["scenarios"] if s["street"] == "river")
        game = PloNeuralGame(WeightedPloSubgame(scenario["board_cards"], scenario["outcomes"]))
        args = argparse.Namespace(seed=2, variant="predictive", baseline="learned", alpha=2.0,
                                  gamma=2.0, epsilon=0.2, hidden_size=16, learning_rate=0.001,
                                  capacity=1000, batch_size=4, train_steps=2, value_steps=2,
                                  average_steps=5, variance_check=False, iterations=2, traversals=4,
                                  max_nodes=200000, checkpoint_iterations=[1, 2])
        torch.manual_seed(args.seed)
        expected, _, _ = reproduce.run(game, args)
        torch.manual_seed(args.seed)
        observed_losses = []
        original_fit = reproduce.fit_vectors

        def fit(*args, **kwargs):
            loss = original_fit(*args, **kwargs)
            observed_losses.append(loss)
            return loss

        def checkpoint(iteration, training, setup, states, average, buffer, config, profile):
            networks = copy.deepcopy(average)
            optimizers = [torch.optim.Adam(n.parameters(), lr=config.learning_rate) for n in networks]
            reproduce.freeze_average(states, networks, optimizers, buffer, config,
                                     np.random.default_rng(iteration), iteration)

        with patch.object(reproduce, "fit_vectors", side_effect=fit):
            actual, _, _ = reproduce.run(game, args, checkpoint)
        expected_losses = [loss for pair in expected["losses"] for r, i, _ in pair for loss in (r, i)]
        self.assertEqual(observed_losses, expected_losses)
        self.assertEqual(actual["strategy_samples_seen"], expected["strategy_samples_seen"])

    def test_first_observed_crossing_and_censoring(self):
        points = [
            {"iteration": i, "pot_normalized_exploitability": q,
             "solve_seconds": float(i), "elapsed_seconds": float(i + 1)}
            for i, q in ((1, 0.3), (5, 0.1), (10, 0.2))
        ]
        targets = first_targets(points, [0.1, 0.01])
        self.assertEqual(targets["0.1"]["first_observed_iteration"], 5)
        self.assertEqual(targets["0.1"]["elapsed_seconds"], 6)
        self.assertEqual(targets["0.01"]["status"], "censored")
        self.assertIsNone(targets["0.01"]["solve_seconds"])
        self.assertEqual(targets["0.01"]["last_observed_iteration"], 10)

    def test_worker_exports_certified_policies(self):
        with tempfile.TemporaryDirectory() as output:
            subprocess.run(  # nosec B603  # nosemgrep
                [sys.executable, str(SCRIPT), "--worker", "--fixture", str(FIXTURE),
                 "--output", output, "--variant", "predictive", "--baseline", "learned",
                 "--iterations", "2", "--traversals", "3", "--checkpoints", "1", "2",
                 "--targets", "1", "0.000000000001", "--seed", "2"],
                check=True, capture_output=True, text=True,
            )
            folder = Path(output)
            report = json.loads((folder / "report.json").read_text())
            self.assertEqual([p["iteration"] for p in report["checkpoints"]], [1, 2])
            self.assertEqual(report["targets"]["1.0"]["first_observed_iteration"], 1)
            for point in report["checkpoints"]:
                raw = (folder / f'policy-{point["iteration"]}.json').read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), point["policy_sha256"])
                check = point["independent_check"]
                self.assertAlmostEqual(check["sequence_form_exploitability"],
                                       check["openspiel_exploitability"], places=6)
                self.assertAlmostEqual(point["pot_normalized_exploitability"],
                                       check["sequence_form_exploitability"] / 2)
                self.assertGreaterEqual(point["solve_seconds"], point["training_seconds"])
                self.assertGreaterEqual(point["elapsed_seconds"], point["solve_seconds"])
                profile = point["training_profile"]
                self.assertGreater(profile["value_samples_seen"], 0)
                self.assertGreaterEqual(profile["sampling_seconds"], profile["replay_write_seconds"])

    def test_invalid_checkpoint_rejected(self):
        with tempfile.TemporaryDirectory() as output:
            result = subprocess.run(  # nosec B603  # nosemgrep
                [sys.executable, str(SCRIPT), "--fixture", str(FIXTURE), "--output", output,
                 "--iterations", "2", "--checkpoints", "3"],
                capture_output=True, text=True,
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid budgets", result.stderr)


if __name__ == "__main__":
    unittest.main()
