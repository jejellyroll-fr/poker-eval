"""Optional OpenSpiel checks for the original-game lift diagnostic."""
import json
import itertools
import subprocess  # nosec B404  # nosemgrep
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import pyspiel
    from research.abstraction_eval import evaluate
    from research.abstraction_eval.local_gaps import local_action_gaps
except ImportError:
    pyspiel = None


@unittest.skipIf(pyspiel is None, "OpenSpiel research environment required")
class LocalGapTests(unittest.TestCase):
    def setUp(self):
        self.game = pyspiel.load_game("kuhn_poker")
        self.infos, _ = evaluate._game_infosets(self.game, 200000)
        self.strategy = {key: {a: 0.5 for a in legal}
                         for key, legal in self.infos.items()}

    def test_counterfactual_values_and_unreachable_rows(self):
        policy = evaluate._TabularPolicy(self.game, self.strategy)
        report = local_action_gaps(self.game, policy, 200000)
        rows = {(r["player"], r["information_state"]): r
                for r in report["information_sets"]}
        initial = rows[(0, "0")]
        self.assertAlmostEqual(initial["counterfactual_reach"], 1 / 3)
        self.assertAlmostEqual(initial["actions"][0]["conditional_value"], -1.25)
        self.assertAlmostEqual(initial["actions"][1]["conditional_value"], -0.5)
        self.assertAlmostEqual(initial["local_gap"], 0.375)
        self.assertAlmostEqual(initial["reach_weighted_local_gap"], 0.125)
        for key in self.strategy:
            if key[0] == 0 and len(key[1]) == 1:
                self.strategy[key] = {0: 0.0, 1: 1.0}
        report = local_action_gaps(self.game, policy, 200000)
        rows = {(r["player"], r["information_state"]): r
                for r in report["information_sets"]}
        self.assertEqual(rows[(1, "0p")]["status"], "zero_counterfactual_reach")
        self.assertIsNone(rows[(1, "0p")]["local_gap"])
        self.assertEqual(rows[(0, "0pb")]["on_policy_reach"], 0)
        self.assertEqual(rows[(0, "0pb")]["status"], "ok")
        with self.assertRaisesRegex(ValueError, "node limit"):
            local_action_gaps(self.game, policy, 1)

    def test_cli_identity_and_false_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mapping = root / "mapping.json"
            strategy = root / "strategy.json"
            report = root / "report.json"
            command = [sys.executable, "-m", "research.abstraction_eval.evaluate",
                       "--abstract-game", "kuhn_poker", "--original-game", "kuhn_poker"]
            subprocess.run(command + ["--write-identity-mapping", str(mapping)],  # nosec B603  # nosemgrep
                           check=True, capture_output=True, text=True)
            strategy.write_text(json.dumps({"game": "kuhn_poker", "policy": [
                {"player": p, "information_state": info,
                 "actions": {str(a): prob for a, prob in self.strategy[(p, info)].items()}}
                for p, info in sorted(self.strategy)]}))
            run = command + ["--strategy", str(strategy), "--mapping", str(mapping),
                             "--local-diagnostics", "--output", str(report)]
            subprocess.run(run, check=True, capture_output=True, text=True)  # nosec B603  # nosemgrep
            result = json.loads(report.read_text())
            self.assertAlmostEqual(result["nash_conv_delta_original_minus_abstract"], 0)
            self.assertEqual(result["mapping_coverage"]["unused_abstract_information_sets"], 0)
            self.assertEqual(len(result["original_local_action_gaps"]["information_sets"]), 12)
            payload = json.loads(mapping.read_text())
            row = next(r for r in payload["information_sets"]
                       if r["player"] == 0 and r["original_information_state"] == "0")
            row["abstract_information_state"] = "1"
            mapping.write_text(json.dumps(payload))
            bad = subprocess.run(run, capture_output=True, text=True)  # nosec B603  # nosemgrep
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn("nonidentity", bad.stderr)
            payload["mapping_type"] = "explicit_user_mapping"
            mapping.write_text(json.dumps(payload))
            subprocess.run(run, check=True, capture_output=True, text=True)  # nosec B603  # nosemgrep
            result = json.loads(report.read_text())
            self.assertEqual(result["mapping_coverage"]["unused_abstract_information_sets"], 1)
            lifted = next(r for r in result["original_local_action_gaps"]["information_sets"]
                          if r["player"] == 0 and r["information_state"] == "0")
            self.assertEqual(lifted["abstract_information_state"], "1")

    def test_lossy_kuhn_against_exhaustive_pure_responses(self):
        fixture = Path(__file__).parent / "fixtures" / "kuhn_merge_v1"
        abstract = pyspiel.load_game("research_kuhn_low_card")
        abstract_infos, _ = evaluate._game_infosets(abstract, 200000)
        strategy, _, _ = evaluate._load_strategy(fixture / "strategy.json")
        mapping, _, _ = evaluate._load_mapping(
            fixture / "mapping.json", abstract, self.game, abstract_infos, self.infos)
        lifted = evaluate._LiftedPolicy(self.game, strategy, mapping)
        source = evaluate._TabularPolicy(abstract, strategy)
        source_value, _ = evaluate._expected_returns(abstract, source, 200000)
        original_value, _ = evaluate._expected_returns(self.game, lifted, 200000)
        for a, b in zip(source_value, original_value):
            self.assertAlmostEqual(a, b)

        def exhaustive_improvements(game, infos, profile):
            value, _ = evaluate._expected_returns(game, profile, 200000)
            improvements = []
            for player in range(2):
                keys = sorted(key for key in infos if key[0] == player)
                best = float("-inf")
                for actions in itertools.product(*(infos[key] for key in keys)):
                    pure = dict(zip(keys, actions))

                    class Response:
                        def action_probabilities(self, state, player_id=None):
                            p = state.current_player() if player_id is None else player_id
                            if p != player:
                                return profile.action_probabilities(state, p)
                            chosen = pure[(p, state.information_state_string(p))]
                            return {a: float(a == chosen) for a in state.legal_actions(p)}

                    response, _ = evaluate._expected_returns(game, Response(), 200000)
                    best = max(best, response[player])
                improvements.append(best - value[player])
            return improvements

        source_quality = evaluate._quality(abstract, source)
        original_quality = evaluate._quality(self.game, lifted)
        for game, infos, profile, quality in [
            (abstract, abstract_infos, source, source_quality),
            (self.game, self.infos, lifted, original_quality),
        ]:
            for actual, expected in zip(quality["player_improvements"],
                                        exhaustive_improvements(game, infos, profile)):
                self.assertAlmostEqual(actual, expected)
        self.assertGreater(original_quality["nash_conv"] - source_quality["nash_conv"], 0.3)
        gaps = local_action_gaps(self.game, lifted, 200000, mapping)
        self.assertTrue(any(r["local_gap"] and r["local_gap"] > 0.5
                            for r in gaps["information_sets"]))


if __name__ == "__main__":
    unittest.main()
