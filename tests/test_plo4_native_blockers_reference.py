import importlib.util
import unittest


@unittest.skipUnless(importlib.util.find_spec("scipy"), "SciPy required for LP reference")
class NativeBlockerReferenceTests(unittest.TestCase):
    def test_river_and_all_street_raise_references(self):
        from research.node_lock_wave1.plo4_native_blockers_reference import solve

        for all_street in (False, True):
            with self.subTest(all_street=all_street):
                result = solve(all_street_raises=all_street)
                self.assertEqual(result["compatible_pairs"], 3)
                self.assertEqual(result["ordered_deals"], 12)
                self.assertEqual(result["raise_streets"], [0, 1, 2] if all_street else [2])
                self.assertAlmostEqual(result["root_oop_ev_bb"]["A"], -5, places=8)
                self.assertAlmostEqual(result["root_oop_ev_bb"]["B"], -8, places=8)

    def test_multi_size_all_street_reference(self):
        from research.node_lock_wave1.plo4_native_blockers_reference import solve

        result = solve(all_street_raises=True, include_half=True)
        self.assertEqual(result["compatible_pairs"], 3)
        self.assertEqual(result["ordered_deals"], 12)
        self.assertEqual(result["raise_streets"], [0, 1, 2])
        self.assertEqual(result["half_bet_streets"], [0, 1, 2])
        self.assertAlmostEqual(result["root_oop_ev_bb"]["A"], -5, places=8)
        self.assertAlmostEqual(result["root_oop_ev_bb"]["B"], -7, places=8)

    def test_swapped_multi_size_reference(self):
        from research.node_lock_wave1.plo4_native_blockers_reference import solve

        result = solve(all_street_raises=True, include_half=True, swap_seats=True)
        self.assertEqual(result["compatible_pairs"], 3)
        self.assertEqual(result["ordered_deals"], 12)
        self.assertEqual(result["raise_streets"], [0, 1, 2])
        self.assertEqual(result["half_bet_streets"], [0, 1, 2])
        self.assertAlmostEqual(result["root_oop_ev_bb"]["A"], 5, places=8)
        self.assertAlmostEqual(result["root_oop_ev_bb"]["B"], 5, places=8)


if __name__ == "__main__":
    unittest.main()
