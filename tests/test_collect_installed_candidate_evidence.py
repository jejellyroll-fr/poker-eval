import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from ci.collect_installed_candidate_evidence import (BASELINE_SHA, MIN_TEST_CASES,
                                                      REQUIRED_MODULES, collect)


class CandidateEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.wheel, self.ext = root / "candidate.whl", root / "pypokereval.so"
        self.wheel.write_bytes(b"wheel")
        self.ext.write_bytes(b"extension")
        self.wrapper = root / "pokereval.py"
        self.wrapper.write_bytes(b"wrapper")
        digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
        self.trial = dict(candidate_sha="a" * 40, wheel_sha256=digest(self.wheel),
                          extension_sha256=digest(self.ext), extension_path=str(self.ext),
                          wrapper_path=str(self.wrapper), wrapper_sha256=digest(self.wrapper),
                          exact={"holdem": [1., 0.], "omaha": [0., 1.],
                          "lowball27": [1., 0.], "27_triple_draw": [1., 0.]},
                          weighted_reference=[599/2664, 319/592, 1259/5328],
                          sample_absolute_tolerance=.015,
                          refusals={"unsupported_game": "RuntimeError", "unknown_game": "ValueError",
                                    "duplicate_card": "ValueError"})
        self.trial["weighted_samples"] = {s: self.trial["weighted_reference"][:]
                                          for s in ("89", "190", "291")}
        self.probe = dict(wrapper=str(self.wrapper), extension=str(self.ext))
        self.paths = [root / n for n in ("trial.json", "probe.json", "junit.xml",
                                          "binding.json", "baseline.json")]
        cases = [{"class": m + ".Test", "name": "test_" + str(i), "verdict": "passed"}
                 for m in REQUIRED_MODULES for i in range(8)]
        self.baseline = {"schema": "pe-installed-baseline/v1", "candidate_sha": BASELINE_SHA,
                         "identity": {"candidate_sha": BASELINE_SHA}, "cases": cases,
                         "probe": {}, "fpdb": {}}
        self.cases = cases
        self.paths[2].write_text(self.junit(cases))
        self.binding = {k: self.trial[k] for k in ("candidate_sha", "wheel_sha256",
                        "extension_sha256", "extension_path", "wrapper_path", "wrapper_sha256")}
        self.binding.update(junit_sha256=digest(self.paths[2]), pytest_exit_code=0)

    @staticmethod
    def junit(cases):
        return ('<testsuite tests="%d" failures="0" errors="0">' % len(cases) + "".join(
            '<testcase classname="%s" name="%s"/>' % (c["class"], c["name"]) for c in cases
        ) + "</testsuite>")

    def collect(self):
        t, p, j, b, base = self.paths
        for path, data in ((t, self.trial), (p, self.probe), (b, self.binding), (base, self.baseline)):
            path.write_text(json.dumps(data))
        return collect(t, p, j, self.wheel, b, base)

    def test_complete_evidence(self):
        result = self.collect()
        self.assertEqual(len(result["baseline_comparison"]["cases"]), len(self.cases))
        self.assertEqual(result["junit"]["modules"]["test_python_split_draw"], 8)

    def test_split_draw_module_required(self):
        self.assertIn("test_python_split_draw", REQUIRED_MODULES)
        cases = [dict(c, **{"class": c["class"].replace("test_python_split_draw", "other")})
                 for c in self.cases]
        self.assertGreaterEqual(len(cases), MIN_TEST_CASES)
        self.baseline["cases"] = cases
        self.paths[2].write_text(self.junit(cases))
        self.binding["junit_sha256"] = hashlib.sha256(self.paths[2].read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, "missing required modules"):
            self.collect()

    def test_case_floor(self):
        cases = [c for c in self.cases if c["name"] == "test_0"]
        self.assertLess(len(cases), MIN_TEST_CASES)
        self.baseline["cases"] = cases
        self.paths[2].write_text(self.junit(cases))
        self.binding["junit_sha256"] = hashlib.sha256(self.paths[2].read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, "missing required modules"):
            self.collect()

    def test_binding_and_extension_are_verified(self):
        self.binding["candidate_sha"] = "b" * 40
        with self.assertRaises(ValueError):
            self.collect()
        self.binding["candidate_sha"] = self.trial["candidate_sha"]
        self.ext.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.collect()

    def test_wrapper_bytes_and_binding_are_verified(self):
        self.binding["wrapper_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "binding mismatch"):
            self.collect()
        self.binding["wrapper_sha256"] = self.trial["wrapper_sha256"]
        self.wrapper.write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "wrapper hash"):
            self.collect()

    def test_samples_and_refusals_are_verified(self):
        original = copy.deepcopy(self.trial)
        for sample in ([.2, .5, .2], [.4, .4, .2], [float("nan"), 0, 1]):
            self.trial["weighted_samples"]["89"] = sample
            with self.assertRaises(ValueError):
                self.collect()
        self.trial = original
        del self.trial["refusals"]
        with self.assertRaises(ValueError):
            self.collect()

    def test_extended_fpdb_routes_and_refusal(self):
        self.trial["extended_exact"] = {"omaha5": [0., 1.], "omaha6": [0., 1.],
                                        "omaha5_8": [.5, .5]}
        self.trial["refusals"]["unsupported_game"] = "ValueError"
        self.collect()
        self.trial["extended_exact"]["omaha5_8"] = [0., 1.]
        with self.assertRaises(ValueError):
            self.collect()

    def test_partial_and_entity_junit_rejected(self):
        for xml in ('<testsuite tests="1"><testcase classname="other" name="x"/></testsuite>',
                    '<!DOCTYPE x [<!ENTITY x "x">]><testsuite/>'):
            self.paths[2].write_text(xml)
            with self.assertRaises(ValueError):
                self.collect()


if __name__ == "__main__":
    unittest.main()
