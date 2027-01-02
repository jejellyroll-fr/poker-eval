"""Fixed-river Studio bridge validation and native enforcement."""
import copy
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import studio_plo4_native as native


def config(binary):
    path = Path(binary).resolve()
    return {"schema": "pe-studio-plo4-native-config/v1", "board": "Ks9d6d2d3d",
            "ranges": [[{"hand": "KcKh9c9h", "weight": 3}, {"hand": "QsJsTc8c", "weight": 2}],
                       [{"hand": "AhQcJdTc", "weight": 3}, {"hand": "AsAdQdTd", "weight": 2}]],
            "pot": 10, "stack": 100, "bet": 10, "big_blind": 1, "iterations": 30,
            "source_commit": "a" * 40, "binary": str(path),
            "binary_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


class NativeBridgeTests(unittest.TestCase):
    def test_windows_executable_name_is_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "pe-plo4-lock-solve.exe"
            binary.write_bytes(b"test")
            command = native.validate(config(binary))
            self.assertEqual(command[0], str(binary.resolve()))

    def test_scenario_identity_and_explicit_width(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "pe-plo4-lock-solve"
            binary.write_bytes(b"test")
            c = config(binary)
            native.validate(c)
            body = {"schema": "pe-studio-plo4-native-result/v1", "config": native.digest(c),
                    "lock": None, "native": {}}
            baseline = {"body": body, "digest": native.digest(body)}
            first = native.scenario(c, baseline, 1, [.4, .9])
            second = native.scenario(c, baseline, 1, [.6, .6])
            self.assertAlmostEqual(3 * .4 + 2 * .9, 3 * .6 + 2 * .6)
            self.assertNotEqual(first["digest"], second["digest"])
            with self.assertRaises(ValueError):
                native.scenario(c, baseline, 1, [.38])
            with self.assertRaises(ValueError):
                native.scenario(c, baseline, 1, [float("nan"), 1])
            with self.assertRaises(ValueError):
                native.scenario_locks(c, baseline, [])
            with self.assertRaises(ValueError):
                native.scenario_locks(c, baseline, [{"key": 1, "action0": [0, 1]}] * 2)
            altered = copy.deepcopy(c)
            altered["pot"] = 20
            with self.assertRaises(ValueError):
                native.scenario(altered, baseline, 1, [.38, 1])
            binary.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                native.validate(c)

    @unittest.skipUnless(os.environ.get("PE_PLO4_LOCK_SOLVE"), "native bridge executable not supplied")
    def test_native_baseline_lock_and_cancel(self):
        c = config(os.environ["PE_PLO4_LOCK_SOLVE"])
        baseline = native.run(c)
        doc = native.scenario(c, baseline, 1, [.38, 1])
        result = native.resolve(c, baseline, doc)
        self.assertEqual(result["body"]["native"]["rows"][1]["action0"], [.38, 1])
        self.assertAlmostEqual(sum(result["body"]["native"]["policy_value_chips"]), 0)
        self.assertGreaterEqual(result["body"]["native"]["unrestricted_exploitability_chips"], 0)
        changed = copy.deepcopy(doc)
        changed["body"]["lock"]["action0"][0] = 0
        with self.assertRaises(ValueError):
            native.resolve(c, baseline, changed)
        with self.assertRaises(InterruptedError):
            native.resolve(c, baseline, doc, cancelled=lambda: True)
        again = native.resolve(c, baseline, doc)
        self.assertEqual(result, again)
        a = native.resolve(c, baseline, native.scenario(c, baseline, 1, [.4, .9]))
        b = native.resolve(c, baseline, native.scenario(c, baseline, 1, [.6, .6]))
        self.assertNotEqual(a["body"]["native"]["rows"][1]["action0"],
                            b["body"]["native"]["rows"][1]["action0"])

    @unittest.skipUnless(os.environ.get("PE_PLO4_LOCK_SOLVE"), "native bridge executable not supplied")
    def test_pure_bet_allows_zero_reach_policy_export(self):
        c = config(os.environ["PE_PLO4_LOCK_SOLVE"])
        baseline = native.run(c)
        for mix in ([0., .5], [0., 0.]):
            with self.subTest(mix=mix):
                result = native.resolve(c, baseline, native.scenario(c, baseline, 0, mix))
                rows = result["body"]["native"]["rows"]
                self.assertEqual(rows[0]["action0"], mix)
                self.assertEqual(len(rows[1]["action0"]), 2)

    @unittest.skipUnless(os.environ.get("PE_PLO4_LOCK_SOLVE"), "native bridge executable not supplied")
    def test_multiple_native_locks(self):
        c = config(os.environ["PE_PLO4_LOCK_SOLVE"])
        baseline = native.run(c)
        locks = [{"key": 0, "action0": [.38, 1]}, {"key": 1, "action0": [0, .62]},
                 {"key": 3, "action0": [1, 0]}]
        document = native.scenario_locks(c, baseline, locks)
        result = native.resolve(c, baseline, document)
        for lock in locks:
            self.assertEqual(result["body"]["native"]["rows"][lock["key"]]["action0"], lock["action0"])
        self.assertIsNone(baseline["body"]["lock"])
        self.assertEqual(result, native.resolve(c, baseline, document))

    @unittest.skipUnless(os.environ.get("PE_PLO4_LOCK_SOLVE"), "native bridge executable not supplied")
    def test_partial_locks_leave_other_hands_optimizable(self):
        c = config(os.environ["PE_PLO4_LOCK_SOLVE"])
        baseline = native.run(c)
        document = native.scenario_locks(c, baseline, [
            {"key": 1, "action0": [.38, None]},
            {"key": 2, "action0": [0., 1.]},
        ])
        result = native.resolve(c, baseline, document)["body"]["native"]
        self.assertAlmostEqual(result["rows"][1]["action0"][0], .38)
        other = native.run(c, [{"key": 1, "action0": [.38, None]},
                               {"key": 2, "action0": [1., 0.]}])["body"]["native"]
        self.assertNotAlmostEqual(result["rows"][1]["action0"][1],
                                  other["rows"][1]["action0"][1], places=5)
        self.assertAlmostEqual(sum(result["policy_value_chips"]), 0)
        with self.assertRaises(ValueError):
            native.scenario(c, baseline, 1, [None, None])


if __name__ == "__main__":
    unittest.main()
