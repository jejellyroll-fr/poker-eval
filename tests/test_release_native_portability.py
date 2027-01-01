import tempfile
import importlib.util
import os
import shutil
import unittest
from pathlib import Path

from ci.verify_release_native import macos_dependency_issues


class MacosDependencyTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "posix" and shutil.which("cp") and shutil.which("bash")
                         and importlib.util.find_spec("yaml"), "Unix packaging tools and PyYAML required")
    def test_binary_copy_failure_prevents_archive(self):
        from ci.rehearse_macos_release import copy_failure_control
        root = Path(__file__).resolve().parents[1]
        result = copy_failure_control(root)
        self.assertTrue(result["detected"])
        self.assertNotEqual(result["exit_code"], 0)
        self.assertFalse(result["archive_created"])

    def test_system_and_packaged_dependencies(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            lib = root / "lib"
            lib.mkdir()
            (lib / "libpoker.dylib").touch()
            binary = root / "bin/pokenum"
            output = ("pokenum:\n"
                      "\t@rpath/libpoker.dylib (compatibility version 1)\n"
                      "\t/usr/lib/libSystem.B.dylib (compatibility version 1)\n"
                      "\t/opt/homebrew/opt/libomp/lib/libomp.dylib (compatibility version 5)\n"
                      "\t@rpath/missing.dylib (compatibility version 1)\n")
            self.assertEqual(macos_dependency_issues(output, binary, binary, lib), [
                "/opt/homebrew/opt/libomp/lib/libomp.dylib", "@rpath/missing.dylib"])

    def test_loader_path_cannot_escape_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            lib = root / "package/lib"
            lib.mkdir(parents=True)
            (root / "outside.dylib").touch()
            binary = root / "package/bin/pokenum"
            output = "image:\n\t@loader_path/../../outside.dylib (compatibility version 1)"
            self.assertEqual(macos_dependency_issues(output, lib / "image.dylib", binary, lib),
                             ["@loader_path/../../outside.dylib"])


if __name__ == "__main__":
    unittest.main()
