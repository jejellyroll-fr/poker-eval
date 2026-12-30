import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from research.node_lock_wave1.native_report import (
    ACTION, FullGame, HANDS_SWAPPED, RIVERS, TURNS, load_profile, realization, response_value,
)


class NativeReportTests(unittest.TestCase):
    def test_complete_profile_and_refusals(self):
        game = FullGame(TURNS, RIVERS, HANDS_SWAPPED)
        reverse = {value: key for key, value in ACTION.items()}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.csv"
            with path.open("w", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(("player", "street", "turn", "river", "history", "hand", "p0"))
                for p in (0, 1):
                    for _, hand, history, turn, river in game.infos[p]:
                        writer.writerow((p, 2 if river else 1 if turn else 0,
                                         TURNS.index(turn) if turn else 0,
                                         RIVERS.index(river) if river else 0,
                                         "".join(reverse[a] for a in history),
                                         HANDS_SWAPPED[p].index(hand), .5))
            profile = load_profile(path, game)
            root, _, _ = game.evaluate(profile)
            x, y = [realization(game, p, profile[p]) for p in (0, 1)]
            self.assertAlmostEqual(root, sum(w * x[a] * y[b] for a, b, w in game.entries))
            self.assertGreaterEqual(response_value(game, 0, profile[1]) + 1e-8, root)
            self.assertGreaterEqual(response_value(game, 1, profile[0]) + 1e-8, -root)
            self.assertLessEqual(response_value(game, 0, profile[1], locked=True),
                                 response_value(game, 0, profile[1]) + 1e-8)
            lines = path.read_text().splitlines()
            path.write_text("\n".join(lines[:-1]) + "\n")
            with self.assertRaisesRegex(ValueError, "cover every"):
                load_profile(path, game)
            path.write_text("\n".join(lines + [lines[-1]]) + "\n")
            with self.assertRaisesRegex(ValueError, "duplicate"):
                load_profile(path, game)

    @unittest.skipUnless(os.environ.get("PE_789_NATIVE"), "native test binary not supplied")
    def test_native_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run([sys.executable, "-m", "research.node_lock_wave1.native_report",
                            "--native", os.environ["PE_789_NATIVE"], "--output-dir", directory],
                           check=True, timeout=180)  # nosec B603
            report = json.loads((Path(directory) / "report.json").read_text())
            self.assertEqual(report["ordered_deals"], 16)
            self.assertLess(report["root_change_b_minus_a_bb"], -2.4)
            self.assertGreater(report["modes"]["B"]["target_path_probability"], .4)
            self.assertEqual(len(report["modes"]["B"]["street_decisions"]), 6)
            self.assertGreater(report["range_drift_a_b"]["shared_decisions"], 0)


if __name__ == "__main__":
    unittest.main()
