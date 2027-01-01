from dataclasses import replace
import unittest

from research.runout_strategy_reports.paired import DecisionKey, Evidence, Study, paired_report


class PairedReportTests(unittest.TestCase):
    def setUp(self):
        prefix = ((0, "check"), (1, "check")) * 2 + ((0, "check"), (1, "bet:pot"))
        self.a = DecisionKey(prefix, 0, (0, 1, 2, 3, 4), ("fold", "call", "raise:pot"))
        self.b = replace(self.a, board=(0, 1, 2, 3, 5))
        self.x = Evidence(self.a, .2, .5, 1, (.4, .6, 0), (0, 1, 2), "enforced")
        self.y = Evidence(self.b, .8, .5, 1, (.9, .1, 0), (0, 2, 3), "enforced")
        self.base = Study("tree", "base", "plo4-high-hu", "bb", "own-reach", (self.x, self.y))
        self.scenario = replace(self.base, generation="scenario")

    def test_exposure_weights_and_independent_root_values(self):
        report = paired_report(self.base, self.scenario, [self.a, self.b])
        self.assertAlmostEqual(report["scenario"]["frequencies"][0], .8)
        self.assertIsNone(report["scenario"]["root_ev"])
        self.assertAlmostEqual(report["scenario"]["enforced_lock_exposure"], .5)
        equal = (replace(self.x, chance=.5), replace(self.y, chance=.5))
        study = replace(self.base, rows=equal, root_ev=12., root_ev_source="independent solve")
        report = paired_report(study, study, [self.a, self.b])
        self.assertAlmostEqual(report["scenario"]["frequencies"][0], .65)
        self.assertEqual(report["scenario"]["root_ev"], 12.)

    def test_composition_zero_exposure_and_selection(self):
        sibling = replace(self.a, board=(0, 1, 2, 3, 6))
        reverse = replace(self.a, board=(0, 1, 2, 4, 3))
        rows = (replace(self.x, reach=0), replace(self.y, reach=1, lock="excluded", reason="blocked"),
                replace(self.x, key=sibling), replace(self.x, key=reverse))
        report = paired_report(self.base, replace(self.scenario, rows=rows), [self.a, self.b])
        self.assertAlmostEqual(report["scenario"]["frequencies"][0], .9)
        self.assertEqual(report["scenario"]["enforced_lock_exposure"], 0)
        self.assertAlmostEqual(report["scenario"]["excluded_lock_exposure"], .8)
        self.assertEqual(len(report["scenario"]["excluded_locks"]), 3)
        self.assertEqual(report["missing_pairs"], [])

    def test_missing_and_incompatible_evidence(self):
        missing = replace(self.scenario, rows=(replace(self.x, frequencies=None, ev=None),))
        report = paired_report(self.base, missing, [self.a, self.b])
        self.assertEqual(report["missing_pairs"], [self.b])
        self.assertIsNone(report["scenario"]["frequencies"])
        self.assertIsNone(report["scenario"]["conditional_action_ev"])
        with self.assertRaises(ValueError):
            paired_report(self.base, replace(self.scenario, utility="chips"), [self.a])
        with self.assertRaises(ValueError):
            paired_report(self.base, replace(self.scenario, rows=(replace(self.x, chance=.3),)), [self.a])
        with self.assertRaises(ValueError):
            paired_report(self.base, replace(self.scenario, rows=(self.x, replace(self.x, reach=.1))), [self.a])
        with self.assertRaises(ValueError):
            replace(self.base, root_ev=1.)

    def test_rare_board_chance_cannot_match_zero_or_different_mass(self):
        tiny = replace(self.x, chance=1e-20)
        base = replace(self.base, rows=(tiny,))
        for chance in (0., 2e-20):
            with self.subTest(chance=chance):
                scenario = replace(self.scenario, rows=(replace(tiny, chance=chance),))
                with self.assertRaisesRegex(ValueError, "chance weights differ"):
                    paired_report(base, scenario, [self.a])
        close = replace(self.scenario, rows=(replace(tiny, chance=1e-20 * (1 + 1e-11)),))
        paired_report(base, close, [self.a])

    def test_order_and_retries(self):
        shuffled = replace(self.scenario, rows=(self.y, self.x, self.y))
        self.assertEqual(paired_report(self.base, self.scenario, [self.a, self.b]),
                         paired_report(self.base, shuffled, [self.b, self.a]))


if __name__ == "__main__":
    unittest.main()
