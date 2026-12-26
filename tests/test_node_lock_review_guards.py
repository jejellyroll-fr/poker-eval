"""Regression tests for the independent restricted-game evidence checks.
AI-assisted original tests.
"""
import tempfile
import unittest
from pathlib import Path
from research.node_lock_wave1.check_plo4_vector_modes import check
from research.node_lock_wave1.plo4_profile_analysis import load_profile
from research.node_lock_wave1.plo4_vector_modes import Control


class EvidenceGuards(unittest.TestCase):
    def test_duplicate_modes_rejected(self):
        line = "mode A iterations 25 root 0 constrained gaps 0 0 unrestricted gaps 0 0\n"
        with self.assertRaises(AssertionError):
            check(line * 3, {"modes": {"A": {"root_oop_ev_bb": 0, "lp_gap_bb": 0}}})

    def test_frozen_policy_requires_complete_export(self):
        try:
            import scipy
        except ImportError:
            self.skipTest("scipy is optional")
        from research.node_lock_wave1.plo4_vector_modes import run
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "policy.csv"
            p.write_text("street,turn,river,history,hand,p0" + chr(10))
            with self.assertRaisesRegex(ValueError, "incomplete"):
                run(p)

    def test_incomplete_profile_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "profile.csv"
            p.write_text("player,street,turn,river,history,hand,p0\n")
            with self.assertRaisesRegex(ValueError, "incomplete"):
                load_profile(p, Control())

    def test_invalid_probability_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "profile.csv"
            p.write_text("player,street,turn,river,history,hand,p0\n0,0,0,0,,0,nan\n")
            with self.assertRaisesRegex(ValueError, "invalid"):
                load_profile(p, Control())


if __name__ == "__main__":
    unittest.main()
