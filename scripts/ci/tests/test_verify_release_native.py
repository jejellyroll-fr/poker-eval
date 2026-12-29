"""Tests for native archive execution validation."""
import io
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from ci.verify_release_native import read_members, verify


class NativeArchiveTests(unittest.TestCase):
    def make_tar(self, root, entries):
        path = root / "release.tar.gz"
        with tarfile.open(path, "w:gz") as archive:
            for name, data in entries:
                member = tarfile.TarInfo(name)
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
        return path

    def test_runs_packaged_binary_with_packaged_libraries(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = self.make_tar(Path(tmp), [
                ("./bin/pokenum", b"binary"), ("./lib/libpoker.so.1", b"library"),
                ("../../escape", b"ignored")])
            def run(args, **kwargs):
                binary = Path(args[0])
                self.assertEqual(binary.read_bytes(), b"binary")
                self.assertEqual((binary.parent.parent / "lib/libpoker.so.1").read_bytes(), b"library")
                return subprocess.CompletedProcess(args, 0, "Holdem Hi: 1.000")
            with patch("ci.verify_release_native.subprocess.run", side_effect=run):
                verify(archive)

    def test_missing_duplicate_and_bad_output_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for entries in ([], [("bin/pokenum", b"x"), ("./bin/pokenum", b"y")]):
                with self.assertRaises(ValueError):
                    read_members(self.make_tar(root, entries))
            archive = self.make_tar(root, [("bin/pokenum", b"x")])
            with patch("ci.verify_release_native.subprocess.run",
                       return_value=subprocess.CompletedProcess([], 0, "wrong")):
                with self.assertRaises(ValueError):
                    verify(archive)
            with patch("ci.verify_release_native.subprocess.run",
                       side_effect=subprocess.CalledProcessError(1, "pokenum")):
                with self.assertRaises(subprocess.CalledProcessError):
                    verify(archive)

    def test_windows_zip_requires_exe(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "release.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("bin/pokenum.exe", b"exe")
            name, files = read_members(archive)
            self.assertEqual(name, "bin/pokenum.exe")
            self.assertEqual(files[name], b"exe")


if __name__ == "__main__":
    unittest.main()
