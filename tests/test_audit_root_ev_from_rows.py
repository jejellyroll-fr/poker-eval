import math
import unittest

from research.strategy_generalization.audit_root_ev_from_rows import (
    assert_root_consistent,
    certified_root_value,
    root_row_value,
    validate_tolerance,
)


def row(**overrides):
    value = {
        "hand": "AsAhQsQh",
        "hand_mask": 15,
        "reach_weight": 0.5,
        "action_probabilities": [0.25, 0.75],
        "conditional_action_ev": [4.0, -2.0],
    }
    value.update(overrides)
    return value


class RootRowAuditValidationTests(unittest.TestCase):
    def test_valid_rows_and_zero_reach_are_accepted(self):
        node = {"rows": [row(), row(hand="AcAdJcTh", hand_mask=240,
                                    reach_weight=0.0)]}
        self.assertAlmostEqual(root_row_value(node), -0.25)

    def test_rejects_non_finite_reach_probabilities_and_evs(self):
        for field, value in (("reach_weight", math.nan),
                             ("reach_weight", math.inf),
                             ("action_probabilities", [math.nan, 1.0]),
                             ("conditional_action_ev", [1.0, math.inf])):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                root_row_value({"rows": [row(**{field: value})]})

    def test_rejects_negative_reach_and_invalid_probabilities(self):
        for probs in ([-0.1, 1.1], [0.2, 0.2], [0.0, 0.0]):
            with self.subTest(probs=probs), self.assertRaises(ValueError):
                root_row_value({"rows": [row(action_probabilities=probs)]})
        with self.assertRaises(ValueError):
            root_row_value({"rows": [row(reach_weight=-0.01)]})

    def test_rejects_missing_or_misaligned_action_vectors(self):
        with self.assertRaises((KeyError, TypeError, ValueError)):
            root_row_value({"rows": [row(conditional_action_ev=[None, -2.0])]})
        with self.assertRaises(ValueError):
            root_row_value({"rows": [row(conditional_action_ev=[1.0])]})
        with self.assertRaises(ValueError):
            root_row_value({"rows": []})

    def test_rejects_duplicate_combo_identity(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            root_row_value({"rows": [row(), row()]})

    def test_rejects_missing_or_non_finite_certified_values(self):
        with self.assertRaises(ValueError):
            certified_root_value({"source_profile": {"policy_value_chips": [1.0]}}, 0)
        with self.assertRaises(ValueError):
            certified_root_value({"source_profile": {"policy_value_chips": [math.nan, 1.0]}}, 0)

    def test_tolerance_and_delta_are_finite_and_valid(self):
        self.assertEqual(validate_tolerance(0.0), 0.0)
        for tolerance in (-1.0, math.nan, math.inf):
            with self.subTest(tolerance=tolerance), self.assertRaises(ValueError):
                validate_tolerance(tolerance)
        with self.assertRaises(ValueError):
            assert_root_consistent(math.nan, 1.0)
        self.assertEqual(assert_root_consistent(1.0, 1.0), 0.0)


if __name__ == "__main__":
    unittest.main()
