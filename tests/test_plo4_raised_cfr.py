import unittest
import hashlib
import json
from collections import Counter
from pathlib import Path

from research.node_lock_wave1.plo4_full_cfr import solve
from research.node_lock_wave1.plo4_modes import TURNS, RIVERS
from research.node_lock_wave1.plo4_river_raise import solve as solve_lp


class RaisedCfrTest(unittest.TestCase):
    def test_multi_action_cfr_against_lp(self):
        reference = solve_lp(all_street_raises=True)
        result = solve(TURNS, RIVERS, tolerance=.02, iterations=5000,
                       swap_seats=True, raises="all")
        self.assertTrue(result["converged"])
        for mode in ("A", "B", "C"):
            self.assertLessEqual(abs(result["modes"][mode]["root_oop_ev_bb"] -
                                     reference["modes"][mode]["root_oop_ev_bb"]), .02)
        self.assertGreater(result["modes"]["B"]["target_path_probability"], .4)

    def test_invalid_raise_abstraction(self):
        with self.assertRaises(ValueError):
            solve(raises="unknown")
        with self.assertRaises(ValueError):
            solve(lock_turn="unknown")
        with self.assertRaises(ValueError):
            solve(include_half=True)

    def test_multi_size_cfr_against_independent_lp(self):
        reference = solve_lp(all_street_raises=True, include_half=True)
        result = solve(TURNS, RIVERS, tolerance=.02, iterations=5000,
                       swap_seats=True, raises="all", include_half=True)
        self.assertTrue(result["converged"])
        self.assertEqual(result["ordered_deals"], 16)
        self.assertEqual(result["sequences"], [2535, 2535])
        self.assertIn("half-pot", result["specification"]["actions"])
        for mode in ("A", "B"):
            self.assertLessEqual(abs(result["modes"][mode]["root_oop_ev_bb"] -
                                     reference["modes"][mode]["root_oop_ev_bb"]), .02)
        self.assertGreater(result["modes"]["B"]["target_path_probability"], .1)

    def test_multi_size_tree_legal_action_counts(self):
        from research.node_lock_wave1.plo4 import Betting
        from research.node_lock_wave1.plo4_river_raise import betting_tree

        counts = Counter()
        def visit(node, state):
            if node[0] == "terminal":
                self.assertTrue(state.terminal)
                return
            self.assertEqual(node[2], state.street)
            self.assertEqual(node[4], tuple(state.actions()))
            counts.update((state.street, action) for action in node[4])
            for action, child in zip(node[4], node[5]):
                visit(child, state.apply(action))

        visit(betting_tree(all_street_raises=True, include_half=True), Betting())
        self.assertEqual([counts[s, "bet_half"] for s in range(3)], [2, 18, 66])
        self.assertEqual([counts[s, "bet_pot"] for s in range(3)], [2, 14, 50])
        self.assertEqual([counts[s, "raise_pot"] for s in range(3)], [4, 16, 28])

    def test_lock_on_every_turn(self):
        result = solve(TURNS, RIVERS, tolerance=.02, iterations=5000,
                       swap_seats=True, raises="all", lock_turn="any")
        self.assertTrue(result["converged"])
        self.assertEqual(result["specification"]["lock_turn"], "any")

    def test_multi_size_lock_on_every_turn(self):
        result = solve(TURNS, RIVERS, tolerance=.02, iterations=5000,
                       swap_seats=True, raises="all", lock_turn="any", include_half=True)
        self.assertTrue(result["converged"])
        self.assertEqual(result["specification"]["lock_turn"], "any")
        self.assertIn("half-pot", result["specification"]["actions"])

    def test_full_deck_report_artifact_integrity(self):
        root = Path(__file__).resolve().parents[1] / "research/node_lock_wave1"
        for name in ("full_multi_size_single_turn.json", "full_multi_size_any_turn.json"):
            with self.subTest(name=name):
                report = json.loads((root / name).read_text())
                digest = hashlib.sha256(json.dumps(
                    report["specification"], sort_keys=True, separators=(",", ":")
                ).encode()).hexdigest()
                self.assertEqual(digest, report["fixture_sha256"])
                self.assertEqual(report["ordered_deals"], 4 * 41 * 40)
                self.assertTrue(report["converged"])
                for mode in ("A", "B"):
                    self.assertLessEqual(report["modes"][mode]["gap_bb"],
                                         report["gap_tolerance_bb"])
                self.assertIsNone(report["modes"]["C"]["gap_bb"])


if __name__ == "__main__":
    unittest.main()
