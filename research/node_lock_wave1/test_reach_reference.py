"""Regression tests for the independent reach/economic reference."""
import unittest
from fractions import Fraction as F

from reach_reference import (
    avoidance_game, chance, decision, deviation_gains, evaluate, leaf, measure,
    mode_experiment, range_selection_experiment, saddle, selection_experiment, texture_experiment, texture_game,
)


class ReachTests(unittest.TestCase):
    def test_modes_and_adaptation(self):
        rows = mode_experiment()
        self.assertEqual([rows[m]["value"] for m in "ABC"], [3, 4, 5])
        self.assertEqual(rows["B"]["profile"]["turn-route"], (1, 0))
        self.assertEqual(rows["B"]["measure"]["infosets"]["river"]["reach"], 0)
        self.assertEqual(rows["C"]["measure"]["infosets"]["river"]["reach"], F(1, 2))
        for mode in "ABC":
            self.assertEqual(rows[mode]["measure"]["terminal_mass"], 1)
            self.assertEqual(rows[mode]["admissible_gains"], (0, 0))
        self.assertGreater(rows["B"]["unrestricted_gains"][1], 0)
        self.assertEqual(rows["misspecification"]["true_value"], -2)
        self.assertEqual(rows["misspecification"]["best_value"], 3)
        self.assertEqual(rows["misspecification"]["cost"], 5)

    def test_observed_and_hidden_classes(self):
        rows = texture_experiment()
        self.assertEqual(rows["uniform"]["pooled_fold"], F(4, 5))
        self.assertEqual(rows["heterogeneous"]["pooled_fold"], F(4, 5))
        self.assertEqual(rows["uniform"]["bluff_values"], (6, 6))
        self.assertEqual(rows["heterogeneous"]["bluff_values"], (-2, 8))
        self.assertEqual(rows["uniform"]["observed"], 6)
        self.assertEqual(rows["heterogeneous"]["always_bluff"], 6)
        self.assertEqual(rows["heterogeneous"]["observed"], F(32, 5))
        self.assertEqual(rows["heterogeneous"]["hidden"], 6)
        self.assertEqual(rows["heterogeneous"]["conditioning_gain"], F(2, 5))
        game = texture_game((F(2, 5), F(9, 10)), reveal=False)
        _, policy = saddle(game)
        row = measure(game, policy)["infosets"]["river"]
        self.assertEqual(row["conditional_actions"], (0, 6))

    def test_selection_denominators(self):
        row = selection_experiment()
        self.assertEqual(row["arrival_mass"], F(3, 5))
        self.assertEqual(row["opportunity_mass"], F(1, 2))
        self.assertEqual(row["bet_mass"], F(2, 5))
        self.assertEqual(row["class_given_arrival"], (F(1, 3), F(2, 3)))
        self.assertEqual(row["class_given_opportunity"], (F(1, 5), F(4, 5)))
        self.assertEqual(row["class_given_bet"], (0, 1))
        self.assertEqual(row["own_bet_conditional_value"], 8)
        self.assertEqual(row["common_bluff_value"], 6)
        self.assertEqual(row["root_value"], F(16, 5))

    def test_private_range_selection_with_blocker(self):
        row = range_selection_experiment()
        self.assertEqual(row["compatible_pairs"], 3)
        self.assertEqual(row["prior_hero"], (F(4, 5), F(1, 5)))
        self.assertEqual(row["prior_villain"], (F(2, 5), F(3, 5)))
        self.assertEqual(row["action_mass"], F(11, 20))
        self.assertEqual(row["posterior_hero"], (F(10, 11), F(1, 11)))
        self.assertEqual(row["posterior_villain"], (F(2, 11), F(9, 11)))
        self.assertEqual(row["terminal_mass"], 1)
        self.assertEqual(row["posterior_mass"], 1)

    def test_counterfactual_reach_excludes_own_action(self):
        root = decision(0, "root", ("exit", "go"), leaf(3),
                        decision(0, "child", ("a", "b"), leaf(1), leaf(7)))
        profile = {"root": (F(1), F(0)), "child": (F(1), F(0))}
        result = measure(root, profile)
        self.assertEqual(result["root"], 3)
        self.assertEqual(result["infosets"]["child"]["reach"], 0)
        self.assertEqual(result["infosets"]["child"]["cf_reach"], 1)
        history = result["infosets"]["child"]["histories"][0]
        self.assertEqual((history["player0"], history["player1"], history["chance"]), (0, 1, 1))
        self.assertEqual(result["infosets"]["child"]["counterfactual_actions"], (1, 7))
        self.assertEqual(result["terminal_mass"], 1)

    def test_shared_information_set_nonunit_counterfactual_mass(self):
        # Chance selects classes with weights 1:4. An opponent independently
        # continues with probability 1/2 in either class. Both histories
        # share the same Hero information set and require one common policy.
        shared_a = decision(0, "shared", ("a", "b"), leaf(10), leaf(0))
        shared_b = decision(0, "shared", ("a", "b"), leaf(0), leaf(10))
        root = chance((F(1, 5), F(4, 5)),
                      decision(1, "gate-a", ("exit", "go"), leaf(0), shared_a),
                      decision(1, "gate-b", ("exit", "go"), leaf(0), shared_b))
        policy = {"gate-a": (F(1, 2), F(1, 2)),
                  "gate-b": (F(1, 2), F(1, 2)), "shared": (F(1, 2), F(1, 2))}
        row = measure(root, policy)["infosets"]["shared"]
        self.assertEqual(row["cf_reach"], F(1, 2))
        self.assertEqual(row["counterfactual_actions"], (F(1), F(4)))
        self.assertEqual(row["conditional_actions"], (F(2), F(8)))

    def test_zero_counterfactual_reach_is_undefined(self):
        root = decision(1, "gate", ("exit", "go"), leaf(0),
                        decision(0, "child", ("a", "b"), leaf(1), leaf(7)))
        policy = {"gate": (F(1), F(0)), "child": (F(1), F(0))}
        row = measure(root, policy)["infosets"]["child"]
        self.assertEqual(row["cf_reach"], 0)
        self.assertIsNone(row["conditional_actions"])
        self.assertIsNone(row["counterfactual_actions"])

    def test_hidden_information_is_not_optimized_per_state(self):
        hidden = chance((F(1, 2), F(1, 2)),
                        decision(0, "same", ("a", "b"), leaf(10), leaf(0)),
                        decision(0, "same", ("a", "b"), leaf(0), leaf(10)))
        public = chance((F(1, 2), F(1, 2)),
                        decision(0, "one", ("a", "b"), leaf(10), leaf(0)),
                        decision(0, "two", ("a", "b"), leaf(0), leaf(10)))
        self.assertEqual(saddle(hidden)[0], 5)
        self.assertEqual(saddle(public)[0], 10)

    def test_root_gain_is_not_sum_of_local_gains(self):
        low, high = F(11, 20), F(4, 5)
        def values(f):
            river = max(F(0), 20 * f - 10)
            turn = max(F(2), river)
            return river, turn, max(F(3), turn)
        delta = tuple(b - a for a, b in zip(values(low), values(high)))
        self.assertEqual(delta, (5, 4, 3))
        self.assertNotEqual(delta[-1], sum(delta))

    def test_invalid_distributions_and_unknown_locks(self):
        game = avoidance_game()
        with self.assertRaises(ValueError):
            saddle(game, {"river-response": (F(1), F(1))})
        with self.assertRaises(ValueError):
            saddle(game, {"missing": (F(1),)})
        with self.assertRaises(ValueError):
            evaluate(game, {})
        with self.assertRaises(ValueError):
            saddle(chance((F(1), F(1)), leaf(0), leaf(1)))

    def test_ties_and_no_flip(self):
        for fold, expected in ((F(1, 2), 0), (F(3, 5), 2), (F(13, 20), 3)):
            self.assertEqual(max(F(0), 20 * fold - 10), expected)
        self.assertEqual(max(F(3), max(F(2), max(F(0), 20 * F(11, 20) - 10))), 3)


if __name__ == "__main__":
    unittest.main()
