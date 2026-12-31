"""Bounded synthetic PLO4 Studio selection and LP integration checks."""
from dataclasses import replace
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tools.studio_plo4_locks import Study, TURNS, RIVERS, digest


class Texture:
    identity = "test-texture/v1"

    def __call__(self, board):
        return 1 if board[3] == TURNS[0] else 2


@unittest.skipUnless(importlib.util.find_spec("scipy"), "optional SciPy unavailable")
class PloStudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.study = Study()

    def test_selection_and_sibling(self):
        study = self.study
        pair = (TURNS[0], RIVERS[0])
        single = study.preview(study.selection("single", (pair,)))
        all_rows = study.preview(study.selection("all"))
        texture = study.preview(study.selection("texture", textures=(1,)), Texture())
        self.assertTrue(all((r["turn"], r["river"]) == pair for r in single["rows"]))
        self.assertTrue(all(r["turn"] == TURNS[0] for r in texture["rows"]))
        self.assertGreater(len(all_rows["rows"]), len(texture["rows"]))
        self.assertGreater(len(texture["rows"]), len(single["rows"]))
        # A structurally excluded sibling can have zero baseline reach.
        self.assertGreater(single["resolution"]["excluded_reasons"]["runout"], 0)
        self.assertGreaterEqual(single["resolution"]["mass"]["excluded"], 0)
        with self.assertRaises(ValueError):
            study.preview(study.selection("texture", textures=(1,)))
        with self.assertRaises(ValueError):
            study.selection("single", (("As", "Ks"),))
        stale = replace(study.selection("single", (pair,)), generation=2)
        with self.assertRaises(ValueError):
            study.preview(stale)

    def test_solve_reopen_and_worker(self):
        study = self.study
        preview = study.preview(study.selection("single", ((TURNS[0], RIVERS[0]),)))
        row = preview["rows"][0]
        key = (row["infoset"], row["combo"])
        doc = study.scenario(preview, {key: (0.38, 0.62, 0.)})
        reopened = json.loads(json.dumps(doc))
        self.assertEqual(study.reopen(preview, reopened)[key], [0.38, 0.62, 0.])
        bad = json.loads(json.dumps(doc))
        bad["body"]["baseline"] = "sha256:" + "0" * 64
        bad["digest"] = digest(bad["body"])
        with self.assertRaises(ValueError):
            study.reopen(preview, bad)
        with self.assertRaises(ValueError):
            study.scenario(preview, {key: (0.4, 0.5, 0.)})
        result = study.solve(preview, doc)
        self.assertEqual(set(result["modes"]), {"baseline", "flop_resolve", "frozen_oop_response"})
        self.assertEqual(len(result["lock_audit"]), 1)
        self.assertEqual(tuple(result["lock_audit"][0]["flop_resolve"]), (0.38, 0.62, 0.))
        for mode in result["modes"].values():
            self.assertLess(mode["oop_locked_nashconv_bb"], 1e-8)
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            source, output = directory / "scenario.json", directory / "result.json"
            source.write_text(json.dumps(doc))
            script = Path(__file__).resolve().parents[1] / "tools/studio_plo4_locks.py"
            subprocess.run([sys.executable, str(script), "--worker", str(source),
                            "--output", str(output)], check=True)
            self.assertEqual(json.loads(output.read_text())["scenario_digest"], doc["digest"])
            # Existing output is never overwritten.
            previous = output.read_bytes()
            again = subprocess.run([sys.executable, str(script), "--worker", str(source),
                                    "--output", str(output)], capture_output=True)
            self.assertNotEqual(again.returncode, 0)
            self.assertEqual(output.read_bytes(), previous)


if __name__ == "__main__":
    unittest.main()
