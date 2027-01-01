import tempfile
import unittest
import zipfile
from pathlib import Path

from ci.artifact_sbom import make_sbom


class ReleaseNoticeContentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.names = ("LICENSE", "LICENCE", "THIRD_PARTY_NOTICES.md")
        for name in self.names:
            (self.root / name).write_bytes((name + "\nnotice\n").encode())
        self.archive = self.root / "release.zip"

    def package(self, transform=lambda data: data):
        with zipfile.ZipFile(self.archive, "w") as archive:
            for name in self.names:
                archive.writestr("share/licenses/" + name, transform((self.root / name).read_bytes()))

    def test_strict_comparison_and_windows_newlines(self):
        self.package()
        make_sbom(self.archive, notice_root=self.root)
        self.package(lambda data: data.replace(b"\n", b"\r\n"))
        with self.assertRaisesRegex(ValueError, "differs"):
            make_sbom(self.archive, notice_root=self.root)
        make_sbom(self.archive, notice_root=self.root, normalize_notice_newlines=True)

    def test_substitution_empty_and_missing_notices_fail(self):
        for replacement in (b"", b"substituted\n"):
            self.package(lambda _: replacement)
            with self.assertRaisesRegex(ValueError, "differs"):
                make_sbom(self.archive, notice_root=self.root, normalize_notice_newlines=True)
        with zipfile.ZipFile(self.archive, "w") as archive:
            archive.writestr("LICENSE", (self.root / "LICENSE").read_bytes())
        with self.assertRaisesRegex(ValueError, "exactly one"):
            make_sbom(self.archive, notice_root=self.root)

    def test_duplicate_notice_and_missing_root_rejected(self):
        self.package()
        with zipfile.ZipFile(self.archive, "a") as archive:
            archive.writestr("other/LICENSE", (self.root / "LICENSE").read_bytes())
        with self.assertRaisesRegex(ValueError, "exactly one"):
            make_sbom(self.archive, notice_root=self.root)
        with self.assertRaisesRegex(ValueError, "requires a notice root"):
            make_sbom(self.archive, normalize_notice_newlines=True)


if __name__ == "__main__":
    unittest.main()
