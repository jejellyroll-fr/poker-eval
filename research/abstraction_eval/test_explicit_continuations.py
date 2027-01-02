"""Exercise explicit off-tree lift rows and independent original-game evaluation."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

try:
    import pyspiel
    from research.abstraction_eval import evaluate
    from research.abstraction_eval.local_gaps import local_action_gaps
    from research.abstraction_eval.continuation_coverage import continuation_coverage
except ImportError:
    pyspiel = None


if pyspiel is not None:
    _TYPE = pyspiel.GameType(
        short_name="test_kuhn_no_open_bet", long_name="Kuhn without opening bet",
        dynamics=pyspiel.GameType.Dynamics.SEQUENTIAL,
        chance_mode=pyspiel.GameType.ChanceMode.EXPLICIT_STOCHASTIC,
        information=pyspiel.GameType.Information.IMPERFECT_INFORMATION,
        utility=pyspiel.GameType.Utility.ZERO_SUM, reward_model=pyspiel.GameType.RewardModel.TERMINAL,
        max_num_players=2, min_num_players=2, provides_information_state_string=True,
        provides_information_state_tensor=False, provides_observation_string=False,
        provides_observation_tensor=False)

    class RestrictedKuhn(pyspiel.Game):
        def __init__(self, params=None):
            info = pyspiel.GameInfo(num_distinct_actions=2, max_chance_outcomes=3, num_players=2,
                                    min_utility=-2., max_utility=2., utility_sum=0., max_game_length=3)
            super().__init__(_TYPE, info, {})

        def new_initial_state(self):
            return RestrictedState(self, pyspiel.load_game("kuhn_poker").new_initial_state())

    class RestrictedState(pyspiel.State):
        def __init__(self, game, underlying):
            super().__init__(game)
            self.game, self.underlying = game, underlying

        def __deepcopy__(self, memo):
            clone = type(self)(self.game, self.underlying.clone())
            memo[id(self)] = clone
            return clone

        def current_player(self):
            return self.underlying.current_player()

        def _legal_actions(self, player):
            if self.underlying.is_player_node() and len(self.underlying.history()) == 2:
                return [0]
            return self.underlying.legal_actions(player)

        def chance_outcomes(self):
            return self.underlying.chance_outcomes()

        def _apply_action(self, action):
            self.underlying.apply_action(action)

        def information_state_string(self, player):
            return self.underlying.information_state_string(player)

        def is_terminal(self):
            return self.underlying.is_terminal()

        def returns(self):
            return self.underlying.returns()

        def __str__(self):
            return str(self.underlying)

    pyspiel.register_game(_TYPE, RestrictedKuhn)


@unittest.skipIf(pyspiel is None, "OpenSpiel research environment required")
class ExplicitContinuationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "mapping.json"
        self.game = pyspiel.load_game("kuhn_poker")
        self.infos, _ = evaluate._game_infosets(self.game, 200000)
        evaluate._write_identity_mapping("kuhn_poker", self.path, 200000)
        self.payload = json.loads(self.path.read_text())
        self.payload.update(schema_version=3, mapping_type="explicit_continuation_v1")
        self.strategy = {k: {a: 1 / len(actions) for a in actions} for k, actions in self.infos.items()}

    def load(self, infos=None):
        self.path.write_text(json.dumps(self.payload))
        return evaluate._load_mapping(self.path, self.game, self.game, self.infos,
                                      self.infos if infos is None else infos)[0]

    def test_fixed_continuation_is_used_in_original_br_and_diagnostics(self):
        entry = next(r for r in self.payload["information_sets"]
                     if r["player"] == 0 and len(r["original_information_state"]) > 1)
        key = (entry["player"], entry["original_information_state"])
        legal = self.infos[key]
        entry.pop("abstract_information_state")
        entry.pop("action_lift")
        entry.update(fixed_policy=[{"action": a, "probability": float(a == legal[0])} for a in legal],
                     continuation_reason="Declared continuation after an added action")
        mapping = self.load()
        coverage = evaluate._mapping_coverage(mapping, self.infos)
        self.assertEqual(coverage["explicit_fixed_continuation_information_sets"], 1)
        lifted = evaluate._LiftedPolicy(self.game, self.strategy, mapping)
        expected = copy.deepcopy(self.strategy)
        expected[key] = {a: float(a == legal[0]) for a in legal}
        direct = evaluate._TabularPolicy(self.game, expected)
        self.assertEqual(evaluate._expected_returns(self.game, lifted, 200000)[0],
                         evaluate._expected_returns(self.game, direct, 200000)[0])
        self.assertEqual(evaluate._quality(self.game, lifted), evaluate._quality(self.game, direct))
        rows = local_action_gaps(self.game, lifted, 200000, mapping)["information_sets"]
        row = next(r for r in rows if (r["player"], r["information_state"]) == key)
        self.assertIsNone(row["abstract_information_state"])
        self.assertEqual(row["continuation_reason"], entry["continuation_reason"])

    def test_identity_has_no_added_action_coverage(self):
        mapping = self.load()
        profile = evaluate._TabularPolicy(self.game, self.strategy)
        result = continuation_coverage(self.game, profile, mapping, 200000)
        self.assertEqual(result["added_actions"], [])
        self.assertEqual(result["continuation_information_sets"], [])

    def test_unmapped_added_action_requires_explicit_zero_mass(self):
        # A synthetic extra original action exercises the translation contract.
        entry = self.payload["information_sets"][0]
        key = (entry["player"], entry["original_information_state"])
        infos = dict(self.infos)
        infos[key] = (*infos[key], 99)
        entry["action_lift"].append({"original_action": 99, "abstract_action": None, "weight": 0})
        mapping = self.load(infos)
        self.assertEqual(evaluate._mapping_coverage(mapping, self.infos)["zero_mass_unmapped_original_actions"], 1)

        class State:
            def current_player(self):
                return key[0]

            def information_state_string(self, player):
                return key[1]

        lifted = evaluate._LiftedPolicy(self.game, self.strategy, mapping)
        self.assertEqual(lifted.action_probabilities(State())[99], 0)
        entry["action_lift"][-1]["weight"] = 0.1
        with self.assertRaisesRegex(ValueError, "zero weight"):
            self.load(infos)
        self.payload["schema_version"] = 2
        with self.assertRaises(ValueError):
            self.load(infos)

    def test_fixed_rows_reject_incomplete_or_ambiguous_continuations(self):
        entry = self.payload["information_sets"][0]
        actions = self.infos[(entry["player"], entry["original_information_state"])]
        entry.pop("abstract_information_state")
        entry.pop("action_lift")
        entry.update(fixed_policy=[{"action": a, "probability": 1 / len(actions)} for a in actions],
                     continuation_reason="Explicit test continuation")
        self.load()
        valid = copy.deepcopy(entry)
        for change in ("missing", "nan", "reason", "source", "duplicate", "mass"):
            entry.clear()
            entry.update(copy.deepcopy(valid))
            if change == "missing":
                entry["fixed_policy"].pop()
            elif change == "nan":
                entry["fixed_policy"][0]["probability"] = float("nan")
            elif change == "reason":
                entry["continuation_reason"] = " "
            elif change == "source":
                entry["abstract_information_state"] = "0"
            elif change == "duplicate":
                entry["fixed_policy"].append(entry["fixed_policy"][0])
            else:
                entry["fixed_policy"][0]["probability"] = 0
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.load()

    def test_restricted_game_lifts_added_bet_and_response_histories(self):
        source = RestrictedKuhn()
        source_infos, _ = evaluate._game_infosets(source, 200000)
        self.payload["abstract_game"] = source.get_type().short_name
        self.payload["abstract_parameters"] = source.get_parameters()
        for entry in self.payload["information_sets"]:
            key = (entry["player"], entry["original_information_state"])
            if key not in source_infos:
                entry.pop("abstract_information_state")
                entry.pop("action_lift")
                entry.update(fixed_policy=[{"action": a, "probability": float(a == 0)} for a in self.infos[key]],
                             continuation_reason="Response to opening bet absent from source")
            else:
                for edge in entry["action_lift"]:
                    if edge["original_action"] not in source_infos[key]:
                        edge.update(abstract_action=None, weight=0)
        self.path.write_text(json.dumps(self.payload))
        mapping, _, _ = evaluate._load_mapping(self.path, source, self.game, source_infos, self.infos)
        self.assertGreater(evaluate._mapping_coverage(mapping, source_infos)
                           ["explicit_fixed_continuation_information_sets"], 0)
        source_rows = {k: {a: 1 / len(v) for a in v} for k, v in source_infos.items()}
        lifted = evaluate._LiftedPolicy(self.game, source_rows, mapping)
        direct_rows = {k: {a: (source_rows[k].get(a, 0.) if k in source_rows else float(a == 0))
                           for a in v} for k, v in self.infos.items()}
        direct = evaluate._TabularPolicy(self.game, direct_rows)
        self.assertEqual(evaluate._expected_returns(self.game, lifted, 200000)[0],
                         evaluate._expected_returns(self.game, direct, 200000)[0])
        self.assertEqual(evaluate._quality(self.game, lifted), evaluate._quality(self.game, direct))
        coverage = continuation_coverage(self.game, lifted, mapping, 200000)
        self.assertTrue(coverage["added_actions"])
        rows = coverage["continuation_information_sets"]
        self.assertTrue(rows)
        self.assertTrue(all(r["player"] == 1 and r["fixed"] for r in rows))
        self.assertEqual(sum(r["on_policy_reach"] for r in rows), 0.)
        # Player 0 can enter the added bet branch in a unilateral deviation.
        self.assertAlmostEqual(sum(r["counterfactual_reach"][0] for r in rows), 1.)
        self.assertEqual(sum(r["counterfactual_reach"][1] for r in rows), 0.)
        with self.assertRaisesRegex(ValueError, "node limit"):
            continuation_coverage(self.game, lifted, mapping, 1)
