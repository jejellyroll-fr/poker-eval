import unittest
from unittest.mock import patch

from .discounted_benchmark import isolated_rss, rss_bytes


class DiscountedRssTests(unittest.TestCase):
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
