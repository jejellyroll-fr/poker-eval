import unittest

from .plo4 import Betting
from .plo4_multi_size_lock import solve
from .plo4_river_raise import betting_tree


class MultiSizeLockTests(unittest.TestCase):
    def test_sizes_and_raise_rights(self):
        root = betting_tree(all_street_raises=True, include_half=True)
        self.assertIn("bet_half", root[4])
        self.assertIn("bet_pot", root[4])
        half = root[5][root[4].index("bet_half")]
        self.assertIn("raise_pot", half[4])
        raised = half[5][half[4].index("raise_pot")]
        self.assertNotIn("raise_pot", raised[4])
        state = Betting().apply("bet_half").apply("raise_pot")
        self.assertEqual(state.pot, 40)
        self.assertNotIn("bet_half", betting_tree()[4])

    def test_restricted_lock_and_independent_responses(self):
        result = solve(("2d",), ("3d",), tolerance=.05)
        self.assertTrue(result["converged"])
        for mode in ("A", "B"):
            self.assertLessEqual(result["modes"][mode]["gap_bb"], .05)
        self.assertGreaterEqual(result["modes"]["C"]["root_oop_ev_bb"] + 1e-8,
                                result["modes"]["B"]["root_oop_ev_bb"])


if __name__ == "__main__":
    unittest.main()
