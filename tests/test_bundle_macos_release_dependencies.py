"""Tests for macOS release dependency relocation."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from ci import bundle_macos_release_dependencies as bundle


class BundleTests(unittest.TestCase):
    def test_minimum_macos_versions(self):
        modern = "Load command 1\n cmd LC_BUILD_VERSION\n platform 1\n minos 15.0\n sdk 26.0\n"
        legacy = "Load command 2\n cmd LC_VERSION_MIN_MACOSX\n version 13.2\n"
        self.assertEqual(bundle.minimum_macos_versions(modern + legacy), [(15, 0, 0), (13, 2, 0)])
        with self.assertRaises(ValueError):
            bundle.minimum_macos_versions("Load command 1\n cmd LC_BUILD_VERSION\n platform 2\n minos 15.0\n")
        with self.assertRaises(ValueError):
            bundle.minimum_macos_versions("no version")

    def test_rejects_unlisted_tools(self):
        for args in ((), ("sh", "-c", "echo unsafe")):
            with self.assertRaisesRegex(ValueError, "unsupported macOS tool"):
                bundle.run(*args)

    def test_dependency_lines_and_runtime_allowlist(self):
        output = "image:\n\t@rpath/libproject.dylib (compatibility version 1.0.0)\n\t/usr/lib/libSystem.B.dylib (compatibility version 1.0.0)\n"
        self.assertEqual(bundle.dependencies(output), [
            "@rpath/libproject.dylib", "/usr/lib/libSystem.B.dylib"
        ])
        for name in ("libomp.dylib", "libzstd.1.dylib", "libSDL2-2.0.0.dylib"):
            self.assertTrue(bundle.runtime_spec(name) is not None)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "unsupported external runtime"):
                bundle.runtime_notice(Path(tmp) / "libunknown.dylib", Path(tmp))

    @unittest.skipUnless(sys.platform == "darwin" and all(shutil.which(x) for x in
                         ("clang", "otool", "install_name_tool", "codesign")), "requires macOS tools")
    def test_relocates_transitive_runtime_and_preserves_notice(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runtime = root / "runtime"
            (runtime / "lib").mkdir(parents=True)
            (runtime / "LICENSE.TXT").write_text("runtime license")
            package = root / "package"
            (package / "bin").mkdir(parents=True)
            (package / "lib").mkdir()
            (root / "runtime.c").write_text("int runtime(void) { return 42; }")
            (root / "project.c").write_text("int runtime(void); int project(void) { return runtime(); }")
            (root / "main.c").write_text("int project(void); int main(void) { return project() != 42; }")

            def compile_(*args):
                subprocess.run(["clang", *map(str, args)], check=True, capture_output=True)

            omp = runtime / "lib/libomp.dylib"
            project = package / "lib/libproject.dylib"
            executable = package / "bin/pokenum"
            compile_("-dynamiclib", root / "runtime.c", "-Wl,-install_name," + str(omp), "-o", omp)
            compile_("-dynamiclib", root / "project.c", omp, "-Wl,-install_name,@rpath/libproject.dylib", "-o", project)
            compile_(root / "main.c", project, "-Wl,-rpath," + str(package / "lib"), "-o", executable)
            self.assertEqual(bundle.bundle(package), 1)
            self.assertEqual(bundle.bundle(package), 0)
            self.assertEqual((package / "share/licenses/libomp/LICENSE.TXT").read_text(), "runtime license")
            import json
            manifest = json.loads((package / "share/runtime-provenance.json").read_text())
            self.assertEqual(len(manifest["runtimes"]), 1)
            self.assertEqual(manifest["runtimes"][0]["formula"], "libomp")
            self.assertEqual(manifest["runtimes"][0]["sha256"], bundle.digest((package / "lib/libomp.dylib").read_bytes()))
            shutil.rmtree(runtime)
            env = {k: v for k, v in os.environ.items() if not k.startswith("DYLD_")}
            subprocess.run([executable], check=True, env=env)


if __name__ == "__main__":
    unittest.main()
