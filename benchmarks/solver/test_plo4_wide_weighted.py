import json
from pathlib import Path
import unittest

from plo4_wide_weighted import (
    BOARDS, CHECKPOINTS, METHODS, compatible_weight, read_records, summarize, validate,
)

DATA = Path(__file__).parent / "experiments" / "issue284_wide_weighted"


class WideWeightedTests(unittest.TestCase):
    def test_partial_targets_are_incomplete(self):
        boards = [("a", "", 1, 1)]
        point = {"spot": "a", "method": "cfr", "iteration": 100,
                 "solve_process_seconds": 70, "certification_process_seconds": 2,
                 "end_to_end_seconds": 72,
                 "certificate": {"exploitability": {"percent_of_reference_pot": 0.05}}}
        result = summarize([point], boards, ["cfr"], (100, 250))["a/cfr"]
        self.assertEqual(result["targets"]["0.1"]["iteration"], 100)
        self.assertEqual(result["targets"]["0.01"]["status"], "incomplete")
        self.assertIsNone(result["wall_budget_seconds"]["60"])
        self.assertEqual(result["wall_budget_seconds"]["180"]["iteration"], 100)
        self.assertEqual(summarize([point], boards, ["cfr"], (100,))["a/cfr"]
                         ["targets"]["0.01"]["status"], "censored")

    def test_published_campaign(self):
        manifest = json.loads((DATA / "manifest.json").read_text())
        records = read_records(DATA / "records.jsonl.gz")
        ranges = {r["spot"]: r for r in read_records(DATA / "ranges.jsonl.gz")}
        self.assertEqual(manifest["width"], 19000)
        self.assertEqual(set(ranges), {b[0] for b in BOARDS})
        expected = {(b[0], method, i) for b in BOARDS for method in METHODS for i in CHECKPOINTS}
        self.assertEqual(len(records), len(expected))
        self.assertEqual({(r["spot"], r["method"], r["iteration"]) for r in records}, expected)
        masses = {spot: compatible_weight(r["ranges"]) for spot, r in ranges.items()}
        identities = {}
        for r in records:
            with self.subTest(spot=r["spot"], method=r["method"], iteration=r["iteration"]):
                cert, lane, tree = r["certificate"], r["lane"], r["tree"]
                self.assertEqual(lane["combos"], 19000)
                self.assertEqual(masses[r["spot"]], r["ordered_compatible_weight"])
                self.assertEqual(cert["strategy_hash"], r["strategy_hash"])
                self.assertEqual(validate(lane, tree, r, cert, masses[r["spot"]],
                                          identities.get(r["spot"])),
                                 identities.setdefault(r["spot"], (tree["tree_hash"],
                                                                    tuple(lane["range_hashes"]))))
                self.assertGreater(r["solve_process_seconds"], 0)
                self.assertGreater(r["certification_process_seconds"], 0)
        self.assertEqual(json.loads((DATA / "summary.json").read_text()),
                         summarize(records, BOARDS, METHODS, CHECKPOINTS))


if __name__ == "__main__":
    unittest.main()
