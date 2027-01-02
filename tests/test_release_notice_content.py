import tempfile
import unittest
import zipfile
import base64
import csv
import hashlib
import io
from pathlib import Path

from ci.artifact_sbom import make_sbom
from ci.verify_release_asset_notices import verify_assets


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

    def test_project_prefix_ignores_dependency_license(self):
        prefix = "share/licenses/poker-eval"
        with zipfile.ZipFile(self.archive, "w") as archive:
            for name in self.names:
                archive.writestr("release/" + prefix + "/" + name, (self.root / name).read_bytes())
            archive.writestr("release/share/licenses/zstd/LICENSE", b"dependency")
        make_sbom(self.archive, notice_root=self.root, notice_prefix=prefix)
        with zipfile.ZipFile(self.archive, "a") as archive:
            archive.writestr("other/" + prefix + "/LICENSE", b"duplicate")
        with self.assertRaisesRegex(ValueError, "exactly one"):
            make_sbom(self.archive, notice_root=self.root, notice_prefix=prefix)

    def test_wheel_uses_its_metadata_license_directory(self):
        wheel = self.root / "example.whl"
        files = {"example-1.dist-info/licenses/" + name: (self.root / name).read_bytes()
                 for name in self.names}
        files["dependency/LICENSE"] = b"dependency"
        record = "example-1.dist-info/RECORD"
        rows = io.StringIO(newline="")
        writer = csv.writer(rows)
        for name, data in files.items():
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            writer.writerow([name, "sha256=" + digest, len(data)])
        writer.writerow([record, "", ""])
        files[record] = rows.getvalue().encode()
        with zipfile.ZipFile(wheel, "w") as archive:
            for name, data in files.items():
                archive.writestr(name, data)
        make_sbom(wheel, notice_root=self.root)
        self.assertEqual(verify_assets([wheel], notice_root=self.root), [wheel])
        nested = {("nested/" + name if name.startswith("example-1.dist-info/licenses/") else name): data
                  for name, data in files.items() if name != record}
        rows = io.StringIO(newline="")
        writer = csv.writer(rows)
        for name, data in nested.items():
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            writer.writerow([name, "sha256=" + digest, len(data)])
        writer.writerow([record, "", ""])
        nested[record] = rows.getvalue().encode()
        with zipfile.ZipFile(wheel, "w") as archive:
            for name, data in nested.items():
                archive.writestr(name, data)
        with self.assertRaisesRegex(ValueError, "exactly one"):
            make_sbom(wheel, notice_root=self.root)

    def test_native_notices_cannot_be_split_across_archive_roots(self):
        prefix = "share/licenses/poker-eval/"
        with zipfile.ZipFile(self.archive, "w") as archive:
            for index, name in enumerate(self.names):
                root = "release-a/" if index == 0 else "release-b/"
                archive.writestr(root + prefix + name, (self.root / name).read_bytes())
        with self.assertRaisesRegex(ValueError, "share one directory"):
            verify_assets([self.archive], notice_root=self.root)

    def test_release_check_compares_native_project_notices(self):
        prefix = "share/licenses/poker-eval/"
        def package(substitute=False):
            with zipfile.ZipFile(self.archive, "w") as archive:
                for name in self.names:
                    data = (self.root / name).read_bytes().replace(b"\n", b"\r\n")
                    archive.writestr(prefix + name, b"substituted" if substitute and name == "LICENSE" else data)
                archive.writestr("share/licenses/dependency/LICENSE", b"dependency")
        package()
        self.assertEqual(verify_assets([self.archive], notice_root=self.root), [self.archive])
        package(substitute=True)
        with self.assertRaisesRegex(ValueError, "differs"):
            verify_assets([self.archive], notice_root=self.root)


if __name__ == "__main__":
    unittest.main()
