"""Independent finite-tree checks for #459 continuation transfer."""

import copy
import unittest

from preflop_transfer_continuation import ContinuationError, assess_continuation_transfer


def terminal(value):
    return {"utility": value}


def decision(player, info, **actions):
    return {"player": player, "info": info, "actions": actions}


def fixture():
    deals = []
    for label, weight, showdown in (("strong", 3, 8), ("weak", 1, -4)):
        continuation = decision(0, "btn_response", fold=terminal(-2), call=terminal(showdown))
        opponent = decision(1, "limper_" + label, fold=terminal(3), continue_=continuation)
        root = decision(0, "btn_root", fold=terminal(0), call=terminal(1), raise_=opponent)
        deals.append({"weight": weight, "root": root})
    native = {
        "btn_root": {"fold": 0, "call": 0, "raise_": 1},
        "btn_response": {"fold": 0, "call": 1},
        "limper_strong": {"fold": "1/2", "continue_": "1/2"},
        "limper_weak": {"fold": 0, "continue_": 1},
    }
    source = {"rfi": {"fold": 0, "raise": 1}, "later": {"fold": 1, "call": 0}}
    mappings = {
        "btn_root": {"source_info": "rfi", "actions": {"fold": "fold", "raise": "raise_"}},
        "btn_response": {"source_info": "later", "actions": {"fold": "fold", "call": "call"}},
    }
    return deals, native, source, mappings


class ContinuationTests(unittest.TestCase):
    def test_exact_hidden_deals_and_later_decision(self):
        result = assess_continuation_transfer(*fixture(), focal_player=0)
        self.assertEqual(result["native_value"], "25/8")
        self.assertEqual(result["transfer_value"], "-1/8")
        self.assertEqual(result["native_minus_transfer"], "13/4")
        self.assertFalse(result["global_exploitability_claim"])

    def test_focal_best_response_uses_information_sets(self):
        deals, native, source, mappings = fixture()
        native["btn_root"] = {"fold": 0, "call": 1, "raise_": 0}
        native["btn_response"] = {"fold": 1, "call": 0}
        result = assess_continuation_transfer(deals, native, source, mappings,
                                              focal_player=0, include_best_response=True)
        br = result["focal_best_response"]
        self.assertEqual(br["value"], "25/8")
        self.assertEqual(br["gain_over_native"], "17/8")
        self.assertEqual(br["gain_over_transfer"], "13/4")
        self.assertEqual(br["information_sets"]["btn_response"]["action_values"]["call"], "16/5")
        self.assertEqual(br["information_sets"]["btn_response"]["best_action"], "call")

    def test_best_response_requires_counterfactual_opponent_policy(self):
        deals, native, source, mappings = fixture()
        native["btn_root"] = {"fold": 1, "call": 0, "raise_": 0}
        source["rfi"] = {"fold": 1, "raise": 0}
        del native["limper_strong"]
        assess_continuation_transfer(deals, native, source, mappings, focal_player=0)
        with self.assertRaisesRegex(ContinuationError, "missing frozen policy"):
            assess_continuation_transfer(deals, native, source, mappings,
                                         focal_player=0, include_best_response=True)

    def test_missing_reachable_continuation_is_rejected(self):
        deals, native, source, mappings = fixture()
        del mappings["btn_response"]
        with self.assertRaisesRegex(ContinuationError, "missing continuation mapping"):
            assess_continuation_transfer(deals, native, source, mappings, focal_player=0)

    def test_unreachable_continuation_needs_no_mapping(self):
        deals, native, source, mappings = fixture()
        source["rfi"] = {"fold": 1, "raise": 0}
        del mappings["btn_response"]
        result = assess_continuation_transfer(deals, native, source, mappings, focal_player=0)
        self.assertEqual(result["transfer_value"], "0")

    def test_illegal_and_incomplete_translations_are_rejected(self):
        for translation in ({"fold": "fold"}, {"fold": "fold", "raise": "all_in"}):
            deals, native, source, mappings = fixture()
            mappings["btn_root"]["actions"] = translation
            with self.assertRaises(ContinuationError):
                assess_continuation_transfer(deals, native, source, mappings, focal_player=0)

    def test_many_to_one_translation_preserves_mass(self):
        deals, native, source, mappings = fixture()
        source["rfi"] = {"fold": "1/4", "small": "1/4", "large": "1/2"}
        mappings["btn_root"]["actions"] = {"fold": "fold", "small": "raise_", "large": "raise_"}
        result = assess_continuation_transfer(deals, native, source, mappings, focal_player=0)
        self.assertEqual(result["transfer_value"], "-3/32")

    def test_inconsistent_information_sets_and_budget_are_rejected(self):
        deals, native, source, mappings = fixture()
        altered = copy.deepcopy(deals)
        altered[1]["root"]["actions"]["extra"] = terminal(0)
        with self.assertRaisesRegex(ContinuationError, "inconsistent information set"):
            assess_continuation_transfer(altered, native, source, mappings, focal_player=0)
        with self.assertRaisesRegex(ContinuationError, "budget"):
            assess_continuation_transfer(deals, native, source, mappings, focal_player=0, max_nodes=2)

    def test_imperfect_recall_and_invalid_probabilities_are_rejected(self):
        deals, native, source, mappings = fixture()
        deals[0]["root"]["actions"]["call"] = decision(
            0, "btn_response", fold=terminal(0), call=terminal(0))
        with self.assertRaisesRegex(ContinuationError, "imperfect recall"):
            assess_continuation_transfer(deals, native, source, mappings, focal_player=0)
        deals, native, source, mappings = fixture()
        native["btn_root"]["raise_"] = "NaN"
        with self.assertRaises(ContinuationError):
            assess_continuation_transfer(deals, native, source, mappings, focal_player=0)


if __name__ == "__main__":
    unittest.main()
