import unittest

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

    def test_lock_on_every_turn(self):
        result = solve(TURNS, RIVERS, tolerance=.02, iterations=5000,
                       swap_seats=True, raises="all", lock_turn="any")
        self.assertTrue(result["converged"])
        self.assertEqual(result["specification"]["lock_turn"], "any")


if __name__ == "__main__":
    unittest.main()
