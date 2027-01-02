import json
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "research/strategy_generalization"
sys.path.insert(0, str(MODULE))
import safety_frontier_transfer as transfer


class FrontierTransferTest(unittest.TestCase):
    def test_active_envelope_breakpoints(self):
        segments = transfer.envelope_segments([{"left": (F(1), F(-1)),
                                                 "right": (F(0), F(2)),
                                                 "inactive": (F(-1), F(0))}])
        self.assertEqual([(a, b, active) for a, b, active in segments],
                         [(F(0), F(1, 3), [["left"]]), (F(1, 3), F(1), [["right"]])])
        self.assertEqual(transfer.active_at([{"left": (F(1), F(-1)), "right": (F(0), F(2))}], F(1, 3)),
                         [["left", "right"]])

    def test_mixture_and_risk_lines(self):
        matrix = {"r0": {"x": 4, "y": 0}, "r1": {"x": 0, "y": 4}}
        left, right = {"r0": 1}, {"r1": 1}
        self.assertEqual(transfer.mix(left, right, F(1, 4), matrix), {"r0": F(3, 4), "r1": F(1, 4)})
        regret, downside = transfer.risk_lines(matrix, left, right, ["x", "y"])
        self.assertEqual(regret, {"x": (0, 4), "y": (4, -4)})
        self.assertEqual(downside["x"], (0, 4))

    def test_all_prior_envelope_tracks_switch_and_ties(self):
        matrix = {"a": {"x": 4, "y": 0}, "b": {"x": 0, "y": 4}}
        result = transfer.prior_ev_envelope(matrix, {"a": 1}, {"b": 1})
        self.assertEqual(result["uniform_ev_line"], {"intercept": "2", "slope": "0"})
        self.assertEqual(result["knots"]["1/2"], {"minimum": "2", "maximum": "2",
                         "minimizing_models": ["x", "y"], "maximizing_models": ["x", "y"]})
        self.assertEqual(result["segments"][0]["maximizing_models"], ["x"])
        self.assertEqual(result["segments"][1]["minimizing_models"], ["x"])

    def test_pinned_report(self):
        raw = (MODULE / "results/safety-semantic-holdout-v1/report.json").read_bytes()
        expected = json.loads((MODULE / "results/safety-frontier-transfer-v3.json").read_text())
        self.assertEqual(transfer.build_report(raw), expected)
        self.assertEqual(transfer.build_report(raw.replace(b"\n", b"\r\n")), expected)
        self.assertEqual(len(expected["prior_sensitivity"]), 9)
        self.assertIn("point:check_call_passive_seat0", expected["prior_sensitivity"])
        with self.assertRaisesRegex(ValueError, "digest"):
            transfer.build_report(raw + b" ")


if __name__ == "__main__":
    unittest.main()
