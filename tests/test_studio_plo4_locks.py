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
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from studio_plo4_editor import format_comparison, reset_selection, save_pair, stop_worker


class Texture:
    identity = "test-texture/v1"

    def __call__(self, board):
        return 1 if board[3] == TURNS[0] else 2


class SelectionResetTests(unittest.TestCase):
    def test_comparison_marks_unavailable_action_values(self):
        mode = {"root_oop_ev_bb": 2., "oop_locked_nashconv_bb": 0.,
                "unrestricted_nashconv_bb": 1., "quality_status": "within_lp_tolerance",
                "street_decision_values": {}, "selected_rows": []}
        lock = {"turn": "2c", "river": "3d", "hand": ["Ac", "Ad", "Kh", "Ks"],
                "actions": ["fold", "call", "raise_pot"], "requested": [.38, .62, 0],
                "baseline": [1, 0, 0], "flop_resolve": [.38, .62, 0],
                "frozen_oop_response": [.38, .62, 0]}
        result = {"modes": {"baseline": mode, "flop_resolve": {**mode, "root_oop_ev_bb": 3.},
                            "frozen_oop_response": mode}, "lock_audit": [lock]}
        text = format_comparison(result)
        self.assertIn("delta +1 bb", text)
        self.assertIn("call 62%", text)
        self.assertEqual(text.count("conditional action EV unavailable"), 3)

    def test_selection_cannot_change_with_active_locks_or_worker(self):
        state = {"preview": {"selection": "single"}, "locks": {"hand": [1, 0, 0]},
                 "process": None, "undo": [{"old": "lock"}], "result": "result", "scenario": "scenario"}
        self.assertFalse(reset_selection(state))
        self.assertEqual(state["preview"], {"selection": "single"})
        state["locks"].clear()
        state["process"] = object()
        self.assertFalse(reset_selection(state))
        state["process"] = None
        self.assertTrue(reset_selection(state))
        self.assertIsNone(state["preview"])
        self.assertIsNone(state["result"])
        self.assertIsNone(state["scenario"])
        self.assertEqual(state["undo"], [])


@unittest.skipUnless(importlib.util.find_spec("scipy"), "optional SciPy unavailable")
class PloStudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.study = Study()

    def test_texture_library_cancel_and_reuse(self):
        from studio_plo4_editor import load_texture_provider
        def unexpected():
            self.fail("existing library should not prompt")
        self.assertEqual(load_texture_provider("existing", unexpected, lambda path: "texture:" + path),
                         ("existing", "texture:existing"))
        self.assertEqual(load_texture_provider("", lambda: "chosen", lambda path: path),
                         ("chosen", "chosen"))
        self.assertEqual(load_texture_provider("", lambda: "", lambda path: path), (None, None))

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

    def test_exact_hand_identity_and_invalid_mixes(self):
        study = self.study
        preview = study.preview(study.selection("all"))
        keys = [(r["infoset"], r["combo"]) for r in preview["rows"][:2]]
        pure = study.scenario(preview, {keys[0]: [0, 1, 0]})
        self.assertEqual(study.reopen(preview, pure), {keys[0]: [0, 1, 0]})
        a = study.scenario(preview, dict(zip(keys, ([.38, .62, 0], [.62, .38, 0]))))
        b = study.scenario(preview, dict(zip(keys, ([.62, .38, 0], [.38, .62, 0]))))
        self.assertNotEqual(a["digest"], b["digest"])
        self.assertNotIn(keys[1], study.reopen(preview, pure))
        for mix in ([-.1, 1.1, 0], [1.1, 0, -.1], [float("nan"), 0, 1]):
            with self.assertRaises(ValueError):
                study.scenario(preview, {keys[0]: mix})
        for field in ("actions",):
            bad = json.loads(json.dumps(pure))
            bad["body"]["locks"][0][field].reverse()
            bad["digest"] = digest(bad["body"])
            with self.assertRaises(ValueError):
                study.reopen(preview, bad)
        bad = json.loads(json.dumps(pure))
        bad["body"]["baseline"] = "stale"
        bad["digest"] = digest(bad["body"])
        with self.assertRaises(ValueError):
            study.reopen(preview, bad)
        preview["rows"][0]["baseline"] = [0, 0, 1]
        self.assertEqual(study.scenario(preview, {keys[0]: [0, 1, 0]}), pure)

    def test_cancel_and_failed_pair_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            stop_worker(proc)
            self.assertIsNotNone(proc.returncode)
            self.assertFalse((directory / "result.json").exists())
            (directory / "id.result.json").write_text("conflicting")
            with self.assertRaises(ValueError):
                save_pair(directory, "id", {"a": 1}, {"b": 2})
            self.assertFalse((directory / "id.scenario.json").exists())
            self.assertEqual((directory / "id.result.json").read_text(), "conflicting")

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
        comparison = format_comparison(result)
        self.assertIn("requested fold 38% / call 62%", comparison)
        self.assertIn("flop_resolve: fold 38% / call 62%", comparison)
        self.assertIn("conditional action EV", comparison)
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
