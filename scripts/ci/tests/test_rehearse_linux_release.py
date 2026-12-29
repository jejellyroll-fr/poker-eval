"""Exercise the release workflow's real packaging step with synthetic inputs."""
from pathlib import Path
import tempfile
import unittest

from ci.rehearse_linux_release import package, release_step


class ReleaseRehearsalTests(unittest.TestCase):
    def test_real_step_accepts_binary_and_rejects_probe_only(self):
        root = Path(__file__).resolve().parents[3]
        script = release_step(root)
        with tempfile.TemporaryDirectory() as tmp:
            for name, with_binary in (("good", True), ("bad", False)):
                fixture = Path(tmp) / name
                fixture.mkdir()
                for entry in ("include", "docs", "LICENSE", "LICENCE", "THIRD_PARTY_NOTICES.md"):
                    (fixture / entry).symlink_to(root / entry, target_is_directory=(root / entry).is_dir())
                probe = fixture / "build/CMakeFiles/probe"
                probe.parent.mkdir(parents=True)
                probe.write_text("probe")
                probe.chmod(0o755)
                (fixture / "build/libtest.a").write_bytes(b"library")
                if with_binary:
                    binary = fixture / "build/pokenum"
                    binary.write_text("#!/bin/sh\nexit 0\n")
                    binary.chmod(0o755)
                result = package(script, fixture, "candidate-test", fixture / "env")
                if with_binary:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertTrue((fixture / "poker-eval-candidate-test-linux-x86_64.tar.gz").is_file())
                    self.assertFalse((fixture / "release_pkg/bin/probe").exists())
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("release_pkg/bin is empty", result.stderr)


if __name__ == "__main__":
    unittest.main()
