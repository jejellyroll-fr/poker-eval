import unittest
from unittest.mock import patch

from .discounted_benchmark import gate_passes, isolated_rss, rss_bytes


class DiscountedRssTests(unittest.TestCase):
    def test_gate_requires_uncensored_comparator_and_heldout_data(self):
        mode = {"samples": [{"reached": True}], "peak_traced_bytes": 1,
                "isolated_peak_rss_bytes": 1}
        case = {"held_out": True, "rmplus_over_hs15_time": 2,
                "modes": {"rmplus": dict(mode), "portfolio_hs15": dict(mode)}}
        self.assertTrue(gate_passes([case]))
        self.assertFalse(gate_passes([]))
        case["modes"]["rmplus"]["samples"] = [{"reached": False}]
        self.assertFalse(gate_passes([case]))
        case["modes"]["rmplus"]["samples"] = []
        self.assertFalse(gate_passes([case]))

    def test_platform_units(self):
        self.assertEqual(rss_bytes(100, "darwin"), 100)
        self.assertEqual(rss_bytes(100, "linux"), 102400)
        with self.assertRaises(ValueError):
            rss_bytes(100, "unknown")

    def test_measurement_uses_intermediary(self):
        with patch("research.portfolio_cfr.discounted_benchmark.subprocess.run") as run:
            run.return_value.stdout = '{"peak_rss_bytes": 123}'
            self.assertEqual(isolated_rss("k9_certified", "rmplus"), 123)
            self.assertIn("--launch", run.call_args.args[0])
            self.assertNotIn("--measure", run.call_args.args[0])

    def test_isolated_measurement(self):
        self.assertGreater(isolated_rss("k9_certified", "portfolio_hs15"), 0)
        with self.assertRaises(ValueError):
            isolated_rss("missing", "rmplus")


if __name__ == "__main__":
    unittest.main()
