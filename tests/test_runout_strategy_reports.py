import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path

from research.runout_strategy_reports.report import (
    Decision, Identity, flop_jobs_report, next_card_report, ordered_runout_report,
    ordered_runouts, report_json,
)


class RunoutReports(unittest.TestCase):
    def setUp(self):
        self.board = (0, 1, 2)
        self.identity = Identity("tree-a", "family-v1", "nlhe", "policy-1",
                                 ((0, "check"),), 1, "turn", self.board,
                                 ("check", "bet:1pot"), "net_chips", "reach_average")
        self.flop_identity = replace(self.identity, street="flop")

    def row(self, board, freq=0.2, reach=1, **changes):
        identity = replace(self.identity, board=board, street={3: "flop", 4: "turn", 5: "river"}[len(board)])
        return replace(Decision(identity, (1 - freq, freq), reach), **changes)

    def test_ordered_blocked_cards(self):
        for dead, n in [((), 49), ((3, 4), 47), ((3, 4, 5, 6), 45)]:
            self.assertEqual(len(list(ordered_runouts(self.board, dead))), n)
        pairs = set(ordered_runouts(self.board, (3, 4, 5, 6, 7, 8, 9, 10), 2))
        oracle = {(a, b) for a in range(11, 52) for b in range(11, 52) if a != b}
        self.assertEqual(pairs, oracle)
        self.assertEqual(len(pairs), 41 * 40)
        self.assertIn((11, 12), pairs)
        self.assertIn((12, 11), pairs)
        with self.assertRaises(ValueError):
            list(ordered_runouts(self.board, (1,)))

    def test_next_card_reach_and_coverage(self):
        rows = [(3, self.row(self.board + (3,), 0.2, 0.5)),
                (4, self.row(self.board + (4,), 0.8, 1, sampled=True)),
                (5, self.row(self.board + (5,), identity=replace(self.identity,
                    board=self.board + (5,), tree="wrong")))]
        report = next_card_report(self.board, (), self.identity, rows)
        self.assertAlmostEqual(report["frequencies"][1], (0.2 * 0.5 + 0.8) / 1.5)
        self.assertAlmostEqual(report["exposure"], 1.5 / 49)
        self.assertAlmostEqual(report["excluded_mass"]["tree_mismatch"], 1 / 49)
        self.assertAlmostEqual(report["censored_mass"], 46 / 49)
        self.assertIn("sampled_policy_coverage", report["warnings"])
        self.assertFalse(report["certified"])
        with self.assertRaises(ValueError):
            next_card_report(self.board, (3,), self.identity, rows)
        weights = {c: (0.75 if c == 3 else 0.25 if c == 4 else 0) for c in range(3, 52)}
        weighted = next_card_report(self.board, (), self.identity, rows[:2], weights)
        self.assertAlmostEqual(weighted["frequencies"][1], (0.75 * 0.5 * 0.2 + 0.25 * 0.8) / 0.625)
        with self.assertRaises(ValueError):
            next_card_report(self.board, (), self.identity, rows, {3: 1})

    def test_independent_jobs_and_retries(self):
        a, b = (0, 1, 2), (0, 13, 26)  # paired/suit-asymmetric identities stay distinct
        targets = {"a": (a, 1), "b": (b, 3)}
        rows = [("a", self.row(a, 0.2, ev=(1, 2))),
                ("b", self.row(b, 0.8, identity=replace(self.identity, board=b,
                    tree="tree-b", generation="policy-b", street="flop")))]
        report = flop_jobs_report(targets, self.flop_identity, rows + rows[:1])
        self.assertAlmostEqual(report["frequencies"][1], 0.65)
        self.assertIsNone(report["ev"])
        self.assertEqual(report["completed_mass"], 4)
        self.assertEqual(report_json(report), report_json(flop_jobs_report(targets, self.flop_identity, rows[::-1])))
        self.assertEqual(json.loads(report_json(report))["schema"], "pe-reach-report/v1")
        with self.assertRaises(ValueError):
            flop_jobs_report(targets, self.flop_identity, rows + [("a", self.row(a, 0.4))])
        missing = flop_jobs_report(targets, self.flop_identity, rows[:1])
        self.assertEqual(missing["censored_mass"], 3)
        self.assertIn("incomplete_target_coverage", missing["warnings"])

    def test_extreme_weights_preserve_conditional_values(self):
        row = self.row(self.board, identity=self.flop_identity,
                       frequencies=(1e-30, 1.0), ev=(1e200, -1e200))
        for weight in (1e-300, 1e200):
            with self.subTest(weight=weight):
                result = flop_jobs_report({"a": (self.board, weight)}, self.flop_identity, [("a", row)])
                self.assertEqual(result["frequencies"], (1e-30, 1.0))
                self.assertEqual(result["ev"], (1e200, -1e200))
        with self.assertRaisesRegex(ValueError, "underflow"):
            flop_jobs_report({"a": (self.board, 1e-250)}, self.flop_identity,
                             [("a", replace(row, reach=1e-100))])
        with self.assertRaisesRegex(ValueError, "overflow"):
            flop_jobs_report({"a": (self.board, 1e308), "b": ((0, 1, 3), 1e308)},
                             self.flop_identity, [])

    def test_ordered_chance_underflow_is_rejected(self):
        cards = tuple(range(48, 52))
        turns = {c: (1e-250 if c == 48 else 1.0 if c == 49 else 0.0) for c in cards}
        rivers = {t: {r: (1.0 if r == next(c for c in cards if c != t) else 0.0)
                      for r in cards if r != t} for t in cards}
        rivers[48] = {49: 1e-100, 50: 1.0, 51: 0.0}
        template = replace(self.identity, street="river")
        with self.assertRaisesRegex(ValueError, "underflow"):
            ordered_runout_report(self.board, tuple(range(3, 48)), template, [], turns, rivers)

    def test_invalid_semantics_and_zero_mass(self):
        a = self.board
        wrong = self.row(a, identity=replace(self.flop_identity, actions=("check", "bet:halfpot")))
        report = flop_jobs_report({"a": (a, 1)}, self.flop_identity, [("a", wrong)])
        self.assertEqual(report["excluded_mass"], {"decision_mismatch": 1})
        self.assertIsNone(report["frequencies"])
        zero = flop_jobs_report({"a": (a, 1)}, self.flop_identity, [("a", self.row(a, reach=0))])
        self.assertIsNone(zero["frequencies"])
        self.assertIn("zero_exposure", zero["warnings"])

    def test_known_zero_reach_keeps_target_mass_without_inventing_policy(self):
        a, b = self.board, (3, 4, 5)
        zero = self.row(a, reach=0, frequencies=None)
        positive = self.row(b, freq=0.8)
        result = flop_jobs_report({"a": (a, 1), "b": (b, 3)}, self.flop_identity,
                                 [("a", zero), ("b", positive)])
        self.assertEqual(result["completed_mass"], 4)
        self.assertEqual(result["excluded_mass"], {})
        self.assertAlmostEqual(result["frequencies"][1], 0.8)
        self.assertIsNone(result["rows"][0]["frequencies"])
        no_mass = flop_jobs_report({"a": (a, 0)}, self.flop_identity, [("a", self.row(a))])
        self.assertIsNone(no_mass["ev"])
        invalid = self.row(a, frequencies=(float("nan"), 1))
        report = flop_jobs_report({"a": (a, 1)}, self.flop_identity, [("a", invalid)])
        self.assertEqual(report["excluded_mass"], {"invalid_policy": 1})

    def test_missing_boards_and_unknown_coverage(self):
        a, b = self.board, (0, 13, 27)
        targets = {"a": (a, 1), "b": (b, 3)}
        empty = flop_jobs_report(targets, self.flop_identity, [])
        self.assertEqual([r["board"] for r in empty["censored"]], [a, b])
        self.assertEqual(empty["censored_mass_by_reason"], {"missing_record": 4})
        partial = flop_jobs_report(targets, self.flop_identity, [("a", self.row(a))])
        self.assertEqual(partial["censored"][0]["board"], b)
        self.assertIn("unknown_policy_coverage", partial["warnings"])

    def test_ordered_turn_river_aggregation(self):
        board = (0, 13, 27, 40)
        template = replace(self.identity, board=board, street="river")
        dead = tuple(range(1, 13))
        legal = [c for c in range(52) if c not in board and c not in dead]
        rows = [(c, self.row(board + (c,), freq=(i + 1) / 100, reach=0.5))
                for i, c in enumerate(legal)]
        report = next_card_report(board, dead, template, rows)
        self.assertAlmostEqual(report["frequencies"][1], (len(legal) + 1) / 200)
        self.assertAlmostEqual(report["exposure"], 0.5)
        self.assertEqual(report["censored_mass"], 0)

    def test_two_street_report_matches_conditional_oracle(self):
        template = replace(self.identity, street="river")
        # A paired flop and a suit-asymmetric set of dead cards.
        board = (0, 13, 27)
        template = replace(template, board=board)
        dead = tuple(range(1, 13)) + (40, 41)
        legal = [c for c in range(52) if c not in board and c not in dead]
        turns = {c: (c + 1) / sum(x + 1 for x in legal) for c in legal}
        rivers = {t: {r: (r + 1) / sum(x + 1 for x in legal if x != t)
                      for r in legal if r != t} for t in legal}
        rows, terms, exposures = [], [], []
        for t in legal:
            for r in legal:
                if r == t:
                    continue
                frequency, reach = (t + r) / 104, (t + 1) / 52
                rows.append(((t, r), self.row(board + (t, r), frequency, reach)))
                exposure = turns[t] * rivers[t][r] * reach
                exposures.append(exposure)
                terms.append(exposure * frequency)
        report = ordered_runout_report(board, dead, template, reversed(rows), turns, rivers)
        self.assertAlmostEqual(report["expected_mass"], 1)
        self.assertAlmostEqual(report["exposure"], sum(exposures))
        self.assertAlmostEqual(report["frequencies"][1], sum(terms) / sum(exposures))
        self.assertEqual(report["censored_mass"], 0)
        self.assertIn((legal[0], legal[1]), [r["id"] for r in report["rows"]])
        self.assertIn((legal[1], legal[0]), [r["id"] for r in report["rows"]])
        with self.assertRaises(ValueError):
            ordered_runout_report(board, dead, template, rows, turns, {})
        with self.assertRaises(ValueError):
            ordered_runout_report(board, dead, template, rows, {legal[0]: 1})

    def test_two_street_cli(self):
        template = replace(self.identity, street="river")
        row = self.row(self.board + (3, 4), 0.8, reach=0.5)
        manifest = {"schema": "pe-reach-input/v1", "mode": "ordered_runout",
                    "board": self.board, "dead": [], "template": asdict(template),
                    "rows": [{"id": [3, 4], "decision": asdict(row)}]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(json.dumps(manifest), encoding="utf-8")
            output = subprocess.check_output(
                [sys.executable, "-m", "research.runout_strategy_reports", str(path)], text=True)
        report = json.loads(output)
        self.assertEqual(report["rows"][0]["id"], [3, 4])
        self.assertAlmostEqual(report["exposure"], 0.5 / (49 * 48))
        self.assertAlmostEqual(report["frequencies"][1], 0.8)

    def test_serial_parallel_equivalence(self):
        targets = {str(i): ((i, 13 + i, 26 + i), i + 1) for i in range(8)}
        def produce(item):
            key, (board, _) = item
            return key, self.row(board, int(key) / 10)
        serial = list(map(produce, targets.items()))
        with ThreadPoolExecutor(max_workers=3) as pool:
            parallel = list(pool.map(produce, reversed(list(targets.items()))))
        self.assertEqual(report_json(flop_jobs_report(targets, self.flop_identity, serial)),
                         report_json(flop_jobs_report(targets, self.flop_identity, parallel)))

    def test_example_cli(self):
        output = subprocess.check_output([sys.executable, "-m", "research.runout_strategy_reports",
                                          "research/runout_strategy_reports/example.json"], text=True)
        report = json.loads(output)
        self.assertAlmostEqual(report["frequencies"][1], 0.65)
        self.assertEqual(report["mode"], "flop_jobs")


if __name__ == "__main__":
    unittest.main()
