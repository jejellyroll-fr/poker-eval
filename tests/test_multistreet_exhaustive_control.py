import copy
import os
import unittest

from research.node_lock_wave1.exhaustive_control import FOLDS, reference, run, verify


class ExhaustiveControlTests(unittest.TestCase):
    def test_thresholds_and_off_path_values(self):
        self.assertEqual(reference(55), ([[3, 2], [2, 1], [0, 1]], 3))
        self.assertEqual(reference(50)[0][2], [0, 0])
        self.assertEqual(reference(60)[0][1], [2, 2])
        self.assertEqual(reference(65)[0][0], [3, 3])
        self.assertEqual(reference(80), ([[3, 6], [2, 6], [0, 6]], 6))

    def test_mutations_are_rejected(self):
        rows = []
        for fold in FOLDS:
            q, root = reference(fold)
            rows.append({"fold": fold / 100, "q": [[float(v) for v in pair] for pair in q],
                         "gaps": [float(b - a) for a, b in q], "root": float(root)})
        verify(rows)
        for field in ("action", "gap", "root", "missing", "duplicate"):
            bad = copy.deepcopy(rows)
            if field == "action":
                bad[5]["q"][1][1] += 5
            elif field == "gap":
                bad[12]["gaps"][0] = 0
            elif field == "root":
                bad[12]["root"] = 3
            elif field == "missing":
                bad.pop()
            else:
                bad.append(bad[0])
            with self.assertRaises(ValueError, msg=field):
                verify(bad)

    @unittest.skipUnless(os.environ.get("PE_789_CONTROL_NATIVE"), "native executable not supplied")
    def test_native_traversal(self):
        report = run(os.environ["PE_789_CONTROL_NATIVE"])
        self.assertEqual(len(report), len(FOLDS))
        self.assertEqual(report[FOLDS.index(65)]["optimal_actions"][0], [0, 1])


if __name__ == "__main__":
    unittest.main()
