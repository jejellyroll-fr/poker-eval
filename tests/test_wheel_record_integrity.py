import base64
import csv
import hashlib
import io
from pathlib import Path
import tempfile
import unittest
import zipfile

from ci.artifact_sbom import make_sbom, verify_wheel_record


RECORD = "demo-1.dist-info/RECORD"


def wheel(path, *, change=None, extra=None, signature=False):
    files = {"demo.py": b"value = 1\n", "demo-1.dist-info/METADATA": b"Name: demo\n"}
    rows = []
    for name, data in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        rows.append([name, "sha256=" + digest, str(len(data))])
    rows.append([RECORD, "", ""])
    if change:
        change(rows, files)
    output = io.StringIO(newline="")
    csv.writer(output, lineterminator="\n").writerows(rows)
    files[RECORD] = output.getvalue().encode()
    if signature:
        files[RECORD + ".jws"] = b"signature"
    if extra:
        files.update(extra)
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)


class WheelRecordTests(unittest.TestCase):
    def test_valid_and_signed_wheel(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "demo-1-py3-none-any.whl"
            wheel(path, signature=True)
            self.assertEqual(verify_wheel_record(path), 2)
            sbom = make_sbom(path, created="2027-01-01T00:00:00Z")
            self.assertIn("Wheel RECORD verified for 2 files", sbom["creationInfo"]["comment"])

    def test_rejects_tampering_and_incomplete_records(self):
        changes = (
            lambda rows, files: files.update({"demo.py": b"tampered"}),
            lambda rows, files: rows.pop(0),
            lambda rows, files: rows.append(rows[0][:]),
            lambda rows, files: rows[0].__setitem__(1, "sha1=weak"),
            lambda rows, files: rows[0].__setitem__(2, "999"),
            lambda rows, files: rows[-1].__setitem__(1, "sha256=invalid"),
            lambda rows, files: rows.append(["missing", "sha256=x", "1"]),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "demo.whl"
            for change in changes:
                wheel(path, change=change)
                with self.subTest(change=change), self.assertRaises(ValueError):
                    make_sbom(path)
            for extra in ({"unlisted": b"x"}, {"other.dist-info/RECORD": b""},
                          {"../outside": b"x"}, {"a\\b": b"x"}):
                wheel(path, extra=extra)
                with self.subTest(extra=extra), self.assertRaises(ValueError):
                    verify_wheel_record(path)


if __name__ == "__main__":
    unittest.main()
