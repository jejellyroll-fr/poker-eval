"""Offline Studio scenario contract and native solver integration (#788)."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import studio_strategy_locks as locks

SOLVER = None

class StudioLocksTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = locks.decode(subprocess.check_output([SOLVER]))["baseline"]

    def solve(self, rows):
        obj = locks.decode(subprocess.check_output(locks.command(SOLVER, rows)))
        self.assertEqual(obj["baseline"], self.base)
        return obj["constrained"]

    def test_native_mixed_pure_and_reset(self):
        rows = locks.apply_selection([None]*4, [0], [0.38, 0.62])
        rows = locks.apply_selection(rows, [2], [0, 1])
        result = self.solve(rows)
        self.assertAlmostEqual(result["mix"][0], 0.62, places=10)
        self.assertAlmostEqual(result["mix"][2], 1, places=10)
        self.assertLess(result["constrained_nashconv"], 0.05)
        self.assertGreaterEqual(result["unrestricted_nashconv"] + 1e-8,
                                result["constrained_nashconv"])
        self.assertEqual(self.solve([None]*4), self.base)

    def test_same_frequency_different_hands(self):
        a = [[0.38, 0.62], [0.62, 0.38], None, None]
        b = [a[1], a[0], None, None]
        self.assertAlmostEqual(sum(x[1] for x in a[:2]), sum(x[1] for x in b[:2]))
        self.assertNotEqual(locks.scenario(self.base, a)["digest"],
                            locks.scenario(self.base, b)["digest"])
        self.assertNotEqual(self.solve(a)["mix"][:2], self.solve(b)["mix"][:2])

    def test_invalid_and_overlapping(self):
        rows = locks.apply_selection([None]*4, [0, 1], [0.38, 0.62])
        for indices in ([0], [2, 2], [4], [], [2, 3, 0]):
            with self.assertRaises(ValueError):
                locks.apply_selection(rows, indices, [1, 0])
        for mix in ([0.38, 0.61], [float("nan"), 1], [-1, 2], [True, 0]):
            with self.assertRaises(ValueError):
                locks.apply_selection([None]*4, [0], mix)
        self.assertEqual(rows[2:], [None, None])

    def test_exact_conditional_values(self):
        result = self.solve([[0, 1]] * 4)
        self.assertAlmostEqual(result["root_ev"], 5)
        self.assertEqual(result["hero_action_ev"], [[5, 10], [0, 0]])
        self.assertEqual(result["villain_action_ev"], [[-5, 0], [-5, -10]])
        checked = self.solve([[1, 0], [1, 0], None, None])
        self.assertAlmostEqual(checked["root_ev"], 2.5)
        self.assertEqual(checked["villain_action_ev"], [None, None])

    def test_reopen_identity_and_immutable_files(self):
        rows = locks.apply_selection([None]*4, [1], [0.38, 0.62])
        doc = locks.scenario(self.base, rows)
        self.assertEqual(locks.reopen(json.loads(locks.canonical(doc)), self.base), rows)
        bad = json.loads(locks.canonical(doc))
        bad["body"]["locks"][0]["actions"].reverse()
        bad["digest"] = locks.digest(bad["body"])
        with self.assertRaises(ValueError):
            locks.reopen(bad, self.base)
        with self.assertRaises(ValueError):
            locks.reopen(doc, dict(self.base, root_ev=123))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "scenario.json"
            locks.write_once(path, doc)
            locks.write_once(path, doc)
            with self.assertRaises(ValueError):
                locks.write_once(path, bad)
            self.assertEqual(json.loads(path.read_text()), doc)

    def test_cancel_stops_worker(self):
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        locks.stop_solver(proc)
        self.assertIsNotNone(proc.returncode)

    def test_selection_snapshot_is_independent(self):
        original = [None] * 4
        history = original[:]
        original[:] = locks.apply_selection(original, [0], [0.38, 0.62])
        original[:] = history
        self.assertEqual(original, [None] * 4)

    def test_native_rejects_bad_inputs(self):
        for arg in ("nan", "-0.2", "1.1", "abc", ""):
            p = subprocess.run([SOLVER, arg, "-1", "-1", "-1"], capture_output=True)
            self.assertNotEqual(p.returncode, 0)
            self.assertEqual(p.stdout, b"")

if __name__ == "__main__":
    SOLVER = sys.argv.pop(1)
    unittest.main()
