"""Optional integration tests requiring PyTorch and OpenSpiel."""

import json
import math
import subprocess  # nosec B404  # nosemgrep
import sys
import tempfile
import unittest
from pathlib import Path

from research.common.fixture import load_game
from research.discounted_deep_cfr.traversal import index_histories


class DiscountedRunnerTests(unittest.TestCase):
    def test_configurable_hidden_depth(self):
        import torch
        from research.discounted_deep_cfr.reproduce import mlp

        model = mlp(3, 8, 2, zero=True, hidden_layers=3)
        self.assertEqual(sum(isinstance(layer, torch.nn.Linear) for layer in model), 4)
        self.assertEqual(tuple(model(torch.ones(1, 3)).shape), (1, 2))
        with self.assertRaises(ValueError):
            mlp(3, 8, 2, hidden_layers=0)

    def test_instant_reset_uses_fresh_optimizer_and_parameters(self):
        import torch
        from research.discounted_deep_cfr.reproduce import fresh_instant_network

        model, optimizer = fresh_instant_network(3, 8, 2, 0.001)
        optimizer.zero_grad()
        model(torch.ones(1, 3)).square().sum().backward()
        optimizer.step()
        self.assertTrue(optimizer.state)
        new_model, new_optimizer = fresh_instant_network(3, 8, 2, 0.001)
        self.assertFalse(new_optimizer.state)
        self.assertTrue(all(a is not b for a, b in zip(model.parameters(), new_model.parameters())))
        self.assertEqual({id(p) for p in new_model.parameters()},
                         {id(p) for group in new_optimizer.param_groups for p in group["params"]})

    def test_history_bound(self):
        game, _ = load_game()
        with self.assertRaises(ValueError):
            index_histories(game, 1)
        histories, states = index_histories(game, 1000)
        self.assertEqual(len(histories), len(states))
        self.assertGreater(len(states), 0)

    def test_variants_and_baseline_ablation(self):
        script = Path(__file__).with_name("reproduce.py")
        with tempfile.TemporaryDirectory() as temporary:
            for variant in ("discounted", "predictive"):
                for baseline in ("learned", "zero"):
                    output = Path(temporary) / variant / baseline
                    command = [sys.executable, str(script), "--variant", variant, "--baseline", baseline,
                               "--iterations", "3", "--traversals", "5", "--train-steps", "2",
                               "--average-steps", "3", "--value-steps", "2", "--hidden-size", "8",
                               "--batch-size", "4", "--output", str(output)]
                    if baseline == "learned":
                        command.append("--variance-check")
                    if variant == "predictive":
                        command.extend(["--regret-fallback", "argmax", "--reset-instant", "--hidden-layers", "3"])
                    subprocess.run(command, check=True, capture_output=True, text=True)  # nosec B603  # nosemgrep
                    report = json.loads((output / "report.json").read_text())
                    self.assertEqual(report["config"]["regret_fallback"],
                                     "argmax" if variant == "predictive" else "uniform")
                    self.assertEqual(report["config"]["reset_instant"], variant == "predictive")
                    self.assertEqual(report["config"]["hidden_layers"], 3 if variant == "predictive" else 2)
                    self.assertEqual(report["strategy_sampling_correction"], "inverse_traverser_prefix_reach")
                    self.assertTrue(report["checkpoint_verified"])
                    self.assertGreater(report["resource_sizes"]["model_parameter_bytes"], 0)
                    self.assertGreater(report["resource_sizes"]["strategy_replay_estimated_bytes"], 0)
                    self.assertGreater(report["resource_sizes"]["value_replay_estimated_bytes"], 0)
                    self.assertGreaterEqual(report["policy_forward_seconds"], 0)
                    self.assertEqual(report["variance_reduction"], baseline == "learned")
                    self.assertTrue(math.isfinite(report["exploitability"]))
                    if baseline == "learned":
                        for moments in report["root_estimator_moments"].values():
                            self.assertAlmostEqual(moments["zero"]["mean"], moments["learned"]["mean"])
                            self.assertGreaterEqual(moments["learned"]["variance"], 0)
                    for row in json.loads((output / "policy.json").read_text()):
                        self.assertAlmostEqual(sum(a["probability"] for a in row["actions"]), 1.0, places=6)


if __name__ == "__main__":
    unittest.main()
