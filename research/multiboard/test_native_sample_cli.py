"""Compare the native sampled CLI with the independent rational smoke oracle."""
import json
from fractions import Fraction
from functools import lru_cache
import os
from pathlib import Path
import subprocess  # nosec B404: local CLI execution
import sys
import tempfile
import unittest

from multiway_smoke import solve
from betting import actions, start_betting, step
from showdown import showdown

HERE = Path(__file__).resolve().parent
BIN = os.environ.get("PE_MULTIBOARD_SAMPLE_BIN")


def single_deal_street_values(fixture, deal, weights, restricted):
    """Independent perfect-information BR for one supplied joint deal."""
    private = fixture["deals"][0]["private"]
    boards = [[b[i:i+2] for i in range(0, 10, 2)] for b in deal["boards"]]
    n = len(private)
    deck = [r + s for r in "23456789TJQKA" for s in "cdhs"]
    initial = start_betting(fixture["stacks"], fixture["button"], fixture["ante"],
                            "pl" if fixture["variant"] == "plo4" else "nl",
                            fold_or_allin=restricted)

    @lru_cache(None)
    def value(state, responder):
        if state.status != "betting":
            awards = showdown(deck, private, [], boards, list(state.contributions),
                              list(state.folded), fixture["button"], fixture["variant"],
                              pot_board_weights=weights)["awards"]
            return tuple(Fraction(awards[p] - state.contributions[p]) for p in range(n))
        children = [value(step(state, action), responder) for action in actions(state)]
        if state.pending[0] == responder:
            return max(children, key=lambda x: x[responder])
        return tuple(sum(child[p] for child in children) / len(children) for p in range(n))

    baseline = value(initial, -1)
    return baseline, [value(initial, p)[p] for p in range(n)]


@unittest.skipUnless(BIN, "set PE_MULTIBOARD_SAMPLE_BIN to the native executable")
class NativeSampleCliTests(unittest.TestCase):
    def run_cli(self, fixture, *args):
        # nosemgrep
        return subprocess.run([BIN, "--fixture", str(fixture), *args],  # nosec B603: explicit argument list
                              text=True, capture_output=True, timeout=60)

    def test_per_pot_weights_match_independent_flop_oracle(self):
        path = HERE / "five-player-fold-or-allin-v1.json"
        weights = [[3, 1], [1, 3], [2, 1], [1, 2]]
        args = ("--samples", "3", "--seed", "123", "--fold-or-allin", "1",
                "--board-weights", "3,1;1,3;2,1;1,2")
        run = self.run_cli(path, *args)
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(report["pot_board_weights"], weights)
        fixture = json.loads(path.read_text())
        private = fixture["deals"][0]["private"]
        fixture["deals"] = [
            {"private": private, "weight": d["weight"],
             "boards": [[b[i:i+2] for i in range(0, 10, 2)] for b in d["boards"]]}
            for d in report["deals"]]
        oracle = solve(fixture, fold_or_allin=True, pot_board_weights=weights)
        for p, row in enumerate(report["players"]):
            self.assertAlmostEqual(row["policy_ev"], float(Fraction(oracle["profile_ev"][p])), places=10)
            self.assertAlmostEqual(row["br_gap"], float(Fraction(oracle["unilateral_gaps"][p])), places=10)
        street = self.run_cli(path, *args, "--streets", "3", "--samples", "1")
        self.assertEqual(street.returncode, 0, street.stderr)
        street_report = json.loads(street.stdout)
        self.assertEqual(street_report["pot_board_weights"], weights)
        baseline, best = single_deal_street_values(fixture, street_report["deals"][0], weights, True)
        for p, row in enumerate(street_report["players"]):
            self.assertAlmostEqual(row["policy_ev"], float(baseline[p]), places=10)
            self.assertAlmostEqual(row["br_ev"], float(best[p]), places=10)
        for bad in ("", "0,0", "1", "1,2,3", "1,2;", "1,-1", "1000000000000001,1"):
            refused = self.run_cli(path, "--samples", "1", "--board-weights", bad)
            self.assertNotEqual(refused.returncode, 0, bad)
            self.assertFalse(refused.stdout)
        refused = self.run_cli(path, "--samples", "3", "--seed", "123", "--fold-or-allin", "1",
                               "--board-weights", "1,1")
        self.assertNotEqual(refused.returncode, 0)
        self.assertFalse(refused.stdout)

    def test_sampled_games_against_rational_oracle(self):
        for name in ("five-player-bomb-smoke-v1.json", "six-player-plo4-smoke-v1.json"):
            with self.subTest(fixture=name):
                path = HERE / name
                args = ("--samples", "3", "--seed", "123")
                run = self.run_cli(path, *args)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(run.stdout, self.run_cli(path, *args).stdout)
                report = json.loads(run.stdout)
                self.assertEqual(report["schema"], "pe-multiboard-sampled-report/v1")
                self.assertEqual(sum(d["weight"] for d in report["deals"]), 3)
                fixture = json.loads(path.read_text())
                private = fixture["deals"][0]["private"]
                fixture["deals"] = [
                    {"private": private, "weight": d["weight"],
                     "boards": [[b[i:i+2] for i in range(0, 10, 2)] for b in d["boards"]]}
                    for d in report["deals"]]
                oracle = solve(fixture)
                for p, row in enumerate(report["players"]):
                    self.assertAlmostEqual(row["policy_ev"], float(Fraction(oracle["profile_ev"][p])), places=10)
                    self.assertAlmostEqual(row["br_gap"], float(Fraction(oracle["unilateral_gaps"][p])), places=10)
                self.assertAlmostEqual(sum(r["policy_ev"] for r in report["players"]), 0, places=10)

    def test_rejects_bad_inputs_and_budget(self):
        path = HERE / "five-player-bomb-smoke-v1.json"
        for args in (("--samples", "0"), ("--capacity", "0"), ("--seed", "-1"),
                     ("--samples", "3", "--capacity", "1"), ("--max-br-nodes", "1")):
            with self.subTest(args=args):
                run = self.run_cli(path, *args)
                self.assertNotEqual(run.returncode, 0)
                self.assertEqual(run.stdout, "")
        fixture = json.loads(path.read_text())
        fixture["deals"][0]["boards"][0][0] = fixture["deals"][0]["private"][0][0]
        with tempfile.TemporaryDirectory() as directory:
            bad = Path(directory) / "bad.json"
            bad.write_text(json.dumps(fixture))
            self.assertNotEqual(self.run_cli(bad).returncode, 0)

    def test_three_street_samples(self):
        for name in ("five-player-bomb-smoke-v1.json", "six-player-plo4-smoke-v1.json"):
            with self.subTest(fixture=name):
                path = HERE / name
                args = ("--samples", "1", "--seed", "123", "--streets", "3")
                run = self.run_cli(path, *args)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(run.stdout, self.run_cli(path, *args).stdout)
                report = json.loads(run.stdout)
                self.assertEqual(report["streets"], 3)
                self.assertEqual(report["scope"], "empirical three-street check/jam game")
                self.assertEqual(sum(d["weight"] for d in report["deals"]), 1)
                if name == "five-player-bomb-smoke-v1.json":
                    # The seeded draw has 7s before 5c. Sorting the suffix
                    # would incorrectly expose 5c as the turn.
                    self.assertEqual(report["deals"][0]["boards"], ["2c3d4h7s5c", "KcKh4sJsTh"])
                self.assertAlmostEqual(sum(p["policy_ev"] for p in report["players"]), 0)
                for player in report["players"]:
                    self.assertGreaterEqual(player["br_gap"], -1e-10)
                refused = self.run_cli(path, *args, "--max-br-nodes", "1")
                self.assertNotEqual(refused.returncode, 0)
                self.assertEqual(refused.stdout, "")
        self.assertNotEqual(self.run_cli(HERE / name, "--streets", "2").returncode, 0)

    def test_restricted_responses_match_oracle_with_unequal_stacks(self):
        fixture = json.loads((HERE / "five-player-fold-or-allin-v1.json").read_text())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.json"
            path.write_text(json.dumps(fixture))
            args = ("--samples", "3", "--seed", "123", "--fold-or-allin", "1")
            run = self.run_cli(path, *args)
            self.assertEqual(run.returncode, 0, run.stderr)
            report = json.loads(run.stdout)
            self.assertTrue(report["fold_or_allin"])
            ordinary = self.run_cli(path, "--samples", "3", "--seed", "123")
            self.assertEqual(ordinary.returncode, 0, ordinary.stderr)
            self.assertNotEqual([r["policy_ev"] for r in report["players"]],
                                [r["policy_ev"] for r in json.loads(ordinary.stdout)["players"]])
            private = fixture["deals"][0]["private"]
            fixture["deals"] = [
                {"private": private, "weight": d["weight"],
                 "boards": [[b[i:i+2] for i in range(0, 10, 2)] for b in d["boards"]]}
                for d in report["deals"]]
            oracle = solve(fixture, fold_or_allin=True)
            for p, row in enumerate(report["players"]):
                self.assertAlmostEqual(row["policy_ev"], float(Fraction(oracle["profile_ev"][p])), places=10)
                self.assertAlmostEqual(row["br_gap"], float(Fraction(oracle["unilateral_gaps"][p])), places=10)
            street = self.run_cli(path, "--samples", "1", "--streets", "3", "--fold-or-allin", "1")
            self.assertEqual(street.returncode, 0, street.stderr)
            self.assertTrue(json.loads(street.stdout)["fold_or_allin"])
            refused = self.run_cli(path, "--fold-or-allin", "2")
            self.assertNotEqual(refused.returncode, 0)
            self.assertEqual(refused.stdout, "")

    def test_nonbinding_restriction_preserves_results(self):
        for name in ("five-player-bomb-smoke-v1.json", "six-player-plo4-smoke-v1.json"):
            path = HERE / name
            ordinary = self.run_cli(path, "--samples", "3", "--seed", "123")
            restricted = self.run_cli(path, "--samples", "3", "--seed", "123", "--fold-or-allin", "1")
            self.assertEqual(ordinary.returncode, 0, ordinary.stderr)
            self.assertEqual(restricted.returncode, 0, restricted.stderr)
            a, b = json.loads(ordinary.stdout), json.loads(restricted.stdout)
            self.assertEqual(a["deals"], b["deals"])
            for x, y in zip(a["players"], b["players"]):
                self.assertAlmostEqual(x["policy_ev"], y["policy_ev"], places=10)
                self.assertAlmostEqual(x["br_gap"], y["br_gap"], places=10)

    def test_strict_json_and_equivalent_escaped_strings(self):
        source = (HERE / "five-player-bomb-smoke-v1.json").read_text()
        original = json.loads(source)
        compact = json.dumps(original, separators=(",", ":"))
        escaped = compact.replace('"schema"', '"sch\\u0065ma"', 1)
        escaped = escaped.replace("nlhe", "\\u006elhe", 1)
        card = original["deals"][0]["private"][0][0]
        escaped_card = f"\\u{ord(card[0]):04x}" + card[1:]
        escaped = escaped.replace('"' + card + '"', '"' + escaped_card + '"', 1)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.json"
            path.write_text(compact)
            expected = self.run_cli(path, "--samples", "1")
            self.assertEqual(expected.returncode, 0, expected.stderr)
            path.write_text(escaped)
            actual = self.run_cli(path, "--samples", "1")
            self.assertEqual(actual.returncode, 0, actual.stderr)
            self.assertEqual(actual.stdout, expected.stdout)
            malformed = (
                compact.replace(',"variant":', '"variant":', 1),
                compact.replace('"schema":', '"schema"', 1),
                compact + " trailing",
                "[" * 32768 + "]" * 32768,
                compact.replace('"schema"', '"sch\\u00xzma"', 1),
            )
            for value in malformed:
                with self.subTest(prefix=value[:60]):
                    path.write_text(value)
                    result = self.run_cli(path)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(result.stdout, "")

    def test_repeated_study(self):
        # nosemgrep
        run = subprocess.run([sys.executable, str(HERE / "sample_study.py"), "--binary", BIN,  # nosec B603: explicit argument list
                              "--samples", "3", "--seeds", "123", "456"],
                             text=True, capture_output=True, check=True, timeout=60)
        report = json.loads(run.stdout)
        self.assertEqual(report["schema"], "pe-multiboard-sampled-study/v1")
        self.assertEqual(len(report["fixtures"]), 2)
        for fixture in report["fixtures"]:
            self.assertEqual([r["seed"] for r in fixture["runs"]], [123, 456])
            self.assertEqual(len(fixture["gap_ranges"]), len(fixture["runs"][0]["players"]))

    def test_three_street_study_records_replay_inputs_and_limits(self):
        command = [sys.executable, str(HERE / "sample_study.py"), "--binary", BIN,
                   "--streets", "3", "--samples", "2", "--seeds", "123", "456",
                   "--capacity", "2", "--max-br-nodes", "10000000"]
        run = subprocess.run(command, text=True, capture_output=True, check=True, timeout=60)  # nosemgrep # nosec B603
        report = json.loads(run.stdout)
        self.assertEqual(report["schema"], "pe-multiboard-sampled-study/v2")
        self.assertEqual(report["streets"], 3)
        self.assertEqual(report["capacity"], 2)
        self.assertEqual(len(report["binary_sha256"]), 64)
        for fixture in report["fixtures"]:
            for row in fixture["runs"]:
                self.assertEqual(sum(d["weight"] for d in row["deals"]), 2)
                self.assertEqual(len(row["private"]), len(row["players"]))
        refused = subprocess.run([*command, "--max-br-nodes", "1"], text=True,  # nosemgrep # nosec B603
                                 capture_output=True, timeout=60)
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(refused.stdout, "")


if __name__ == "__main__":
    unittest.main()
