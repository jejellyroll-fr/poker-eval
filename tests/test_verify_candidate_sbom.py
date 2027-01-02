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
