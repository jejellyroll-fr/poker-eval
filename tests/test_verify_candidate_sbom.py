import base64
import copy
import csv
import hashlib
import io
from pathlib import Path
import tempfile
import unittest
import zipfile

from ci.artifact_sbom import make_sbom
from ci.verify_candidate_sbom import sha256, verify


class CandidateSbomTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.wheel = self.root / "example.whl"
        files = {"pokereval.py": b"wrapper", "pypokereval.so": b"extension"}
        for name in ("LICENSE", "LICENCE", "THIRD_PARTY_NOTICES.md"):
            data = (name + "\n").encode()
            (self.root / name).write_bytes(data)
            files["example.dist-info/licenses/" + name] = data
        record = "example.dist-info/RECORD"
        stream = io.StringIO(newline="")
        writer = csv.writer(stream, lineterminator="\n")
        for name, data in files.items():
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            writer.writerow((name, "sha256=" + digest, len(data)))
        writer.writerow((record, "", ""))
        files[record] = stream.getvalue().encode()
        with zipfile.ZipFile(self.wheel, "w") as archive:
            for name, data in files.items():
                archive.writestr(name, data)
        self.sbom = make_sbom(self.wheel, require_notices=True, notice_root=self.root)
        self.evidence = {"schema": "pe-installed-candidate-evidence/v1", "passed": True,
                         "tests_run": 1, "failures": [], "errors": [],
                         "source_revision": "a" * 40, "wheel": self.wheel.name,
                         "wheel_sha256": sha256(self.wheel.read_bytes()), "loaded_modules": {
                             "pokereval": {"path": "/env/pokereval.py", "sha256": sha256(b"wrapper")},
                             "pypokereval": {"path": "/env/pypokereval.so", "sha256": sha256(b"extension")}}}

    def test_valid(self):
        result = verify(self.wheel, self.sbom, self.evidence, self.root)
        self.assertTrue(result["installed_modules_verified"])
        self.assertFalse(result["license_rights_reviewed"])

    def test_collected_evidence_v2(self):
        from ci.collect_installed_candidate_evidence import REQUIRED_MODULES, MIN_TEST_CASES

        revision = self.evidence["source_revision"]
        digest = self.evidence["wheel_sha256"]
        trial = {"schema": "pe-fpdb-candidate-trial/v1", "candidate_sha": revision,
                 "wheel": self.wheel.name, "wheel_sha256": digest,
                 "wrapper_path": "/env/pokereval.py", "wrapper_sha256": sha256(b"wrapper"),
                 "extension_path": "/env/pypokereval.so",
                 "extension_sha256": sha256(b"extension")}
        binding = {key: trial[key] for key in ("candidate_sha", "wheel_sha256", "wrapper_path",
                                                "wrapper_sha256", "extension_path", "extension_sha256")}
        binding.update(junit_sha256="b" * 64, pytest_exit_code=0)
        evidence = {"schema": "pe-installed-candidate-evidence/v2", "candidate_sha": revision,
                    "trial": trial, "probe": {"wrapper": trial["wrapper_path"],
                                               "extension": trial["extension_path"]},
                    "junit": {"test_cases": MIN_TEST_CASES, "errors": 0, "failures": 0,
                              "modules": {m: 1 for m in REQUIRED_MODULES},
                              "sha256": "b" * 64, "binding": binding}}
        self.assertTrue(verify(self.wheel, self.sbom, evidence, self.root)["installed_modules_verified"])
        for section, key, value in (("trial", "extension_sha256", "0" * 64),
                                    ("trial", "wrapper_sha256", "0" * 64),
                                    ("probe", "wrapper", "/other/pokereval.py"),
                                    ("junit", "failures", 1)):
            changed = copy.deepcopy(evidence)
            changed[section][key] = value
            with self.subTest(section=section), self.assertRaises(ValueError):
                verify(self.wheel, self.sbom, changed, self.root)

    def test_missing_module_hashes_are_rejected(self):
        for module in ("pokereval", "pypokereval"):
            evidence = copy.deepcopy(self.evidence)
            del evidence["loaded_modules"][module]["sha256"]
            with self.subTest(module=module), self.assertRaises(ValueError):
                verify(self.wheel, self.sbom, evidence, self.root)

    def test_tampering(self):
        for change in ("wheel", "module", "file", "license", "relationship", "notice", "failed"):
            sbom, evidence = copy.deepcopy(self.sbom), copy.deepcopy(self.evidence)
            if change == "wheel":
                evidence["wheel_sha256"] = "0" * 64
            elif change == "module":
                evidence["loaded_modules"]["pypokereval"]["sha256"] = "0" * 64
            elif change == "file":
                sbom["files"].pop()
            elif change == "license":
                sbom["files"][0]["licenseConcluded"] = "BSD-3-Clause"
            elif change == "relationship":
                sbom["relationships"].pop()
            elif change == "notice":
                (self.root / "LICENSE").write_bytes(b"changed")
            else:
                evidence["passed"] = False
            with self.subTest(change=change), self.assertRaises(ValueError):
                verify(self.wheel, sbom, evidence, self.root)


if __name__ == "__main__":
    unittest.main()
