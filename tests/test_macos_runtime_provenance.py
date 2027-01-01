"""Exercise provenance validation using small release archives."""

import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest

from ci.macos_runtime_provenance import MANIFEST, digest, verify_archive


class RuntimeProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.archive = Path(self.temp.name) / "release.tar.gz"
        self.files = {
            "lib/libomp.dylib": b"signed runtime",
            "share/licenses/libomp/LICENSE.TXT": b"notice",
        }
        self.record = {
            "path": "lib/libomp.dylib",
            "formula": "libomp",
            "source_sha256": digest(b"upstream runtime"),
            "sha256": digest(b"signed runtime"),
            "notices": {"share/licenses/libomp/LICENSE.TXT": digest(b"notice")},
        }

    def pack(self, records=None):
        files = dict(self.files)
        if records is not None:
            files[MANIFEST] = json.dumps({"schema": 1, "runtimes": records}).encode()
        with tarfile.open(self.archive, "w:gz") as tar:
            for name, data in files.items():
                member = tarfile.TarInfo(name)
                member.size = len(data)
                tar.addfile(member, io.BytesIO(data))

    def test_valid_and_no_external_runtimes(self):
        self.pack([self.record])
        verify_archive(self.archive)
        self.files.clear()
        self.pack()
        verify_archive(self.archive)

    def test_missing_manifest_or_unlisted_runtime(self):
        self.pack()
        with self.assertRaisesRegex(ValueError, "lack provenance"):
            verify_archive(self.archive)
        self.pack([])
        with self.assertRaisesRegex(ValueError, "does not cover"):
            verify_archive(self.archive)

    def test_tampered_runtime_and_notice(self):
        for path in self.files:
            with self.subTest(path=path):
                original = self.files[path]
                self.files[path] = b"changed"
                self.pack([self.record])
                with self.assertRaisesRegex(ValueError, "digest mismatch"):
                    verify_archive(self.archive)
                self.files[path] = original

    def test_invalid_records(self):
        for records in (
            [self.record, self.record],
            [dict(self.record, path="lib/../libomp.dylib")],
            [dict(self.record, formula="zstd")],
            [dict(self.record, source_sha256="unknown")],
            [dict(self.record, notices={})],
        ):
            with self.subTest(records=records):
                self.pack(records)
                with self.assertRaises(ValueError):
                    verify_archive(self.archive)

    def test_rejects_nonregular_notice(self):
        self.pack([self.record])
        with tarfile.open(self.archive, "r:gz") as tar:
            members = [(member, tar.extractfile(member).read()) for member in tar]
        with tarfile.open(self.archive, "w:gz") as tar:
            for member, data in members:
                if member.name.endswith("LICENSE.TXT"):
                    member.type = tarfile.SYMTYPE
                    member.linkname = "/tmp/notice"
                    member.size = 0
                    tar.addfile(member)
                else:
                    tar.addfile(member, io.BytesIO(data))
        with self.assertRaisesRegex(ValueError, "missing regular"):
            verify_archive(self.archive)


if __name__ == "__main__":
    unittest.main()
