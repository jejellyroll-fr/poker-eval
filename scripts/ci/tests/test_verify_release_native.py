"""Tests for native archive execution validation."""
import io
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from ci.verify_release_native import read_members, verify, verify_linux_dependencies, verify_elf_archive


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
            with (patch("ci.verify_release_native.verify_linux_dependencies"),
                  patch("ci.verify_release_native.verify_elf_archive"),
                  patch("ci.verify_release_native.subprocess.run", side_effect=run)):
                verify(archive)

    def test_missing_duplicate_and_bad_output_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for entries in ([], [("bin/pokenum", b"x"), ("./bin/pokenum", b"y")]):
                with self.assertRaises(ValueError):
                    read_members(self.make_tar(root, entries))
            archive = self.make_tar(root, [("bin/pokenum", b"x")])
            with (patch("ci.verify_release_native.verify_linux_dependencies"),
                  patch("ci.verify_release_native.verify_elf_archive"),
                  patch("ci.verify_release_native.subprocess.run",
                        return_value=subprocess.CompletedProcess([], 0, "wrong"))):
                with self.assertRaises(ValueError):
                    verify(archive)
            with (patch("ci.verify_release_native.verify_linux_dependencies"),
                  patch("ci.verify_release_native.verify_elf_archive"),
                  patch("ci.verify_release_native.subprocess.run",
                        side_effect=subprocess.CalledProcessError(1, "pokenum"))):
                with self.assertRaises(subprocess.CalledProcessError):
                    verify(archive)

    def test_linux_rejects_build_tree_fallback_and_missing_libraries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            libdir = root / "lib"
            libdir.mkdir()
            packaged = libdir / "libpoker_core.so"
            packaged.touch()
            external = root / "libpoker_core.so"
            external.touch()
            for target, accepted in ((str(packaged), True), (str(external), False),
                                     ("not found", False)):
                output = f"libpoker_core.so => {target} (0x1234)\n"
                with patch("ci.verify_release_native.subprocess.run",
                           return_value=subprocess.CompletedProcess([], 0, output, "")):
                    if accepted:
                        verify_linux_dependencies(root / "pokenum", libdir, {})
                    else:
                        with self.assertRaises(ValueError):
                            verify_linux_dependencies(root / "pokenum", libdir, {})

    def test_cross_architecture_archive_requires_project_libraries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            libdir = root / "lib"
            libdir.mkdir()
            output = " 0x01 (NEEDED) Shared library: [libpoker_core.so]"
            with patch("ci.verify_release_native.subprocess.run",
                       return_value=subprocess.CompletedProcess([], 0, output)):
                with self.assertRaisesRegex(ValueError, "missing from archive"):
                    verify_elf_archive(root / "pokenum", libdir)
                (libdir / "libpoker_core.so").touch()
                verify_elf_archive(root / "pokenum", libdir)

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
