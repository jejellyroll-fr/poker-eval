"""Synthetic tests for the development-only native process boundary."""

import hashlib
import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "research/strategy_generalization/run_prospective_economic_v2_development.py"
SPEC = importlib.util.spec_from_file_location("development_launcher_security", MODULE)
runner = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(runner)


class DevelopmentLauncherSecurityTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="synthetic launch é ")
        self.addCleanup(self.temporary.cleanup)
        self.output = Path(self.temporary.name) / "output"
        self.output.mkdir()
        self.native = b'#!/bin/sh\nprintf "%s\\n" "$@"\nprintf "HOME=%s\\n" "${HOME-unset}"\n'
        self.digest = hashlib.sha256(self.native).hexdigest()
        self.command = ["ignored-untrusted-path"]
        for option in runner.NATIVE_OPTIONS:
            value = (str(self.output / (option[2:] + ".json"))
                     if option in ("--tree-manifest", "--frozen-strategy", "--output")
                     else "é space;$(not-a-command)")
            self.command.extend((option, value))

    def test_literal_arguments_and_private_environment(self):
        with patch.object(runner, "OUTPUT_DIR", self.output), patch.object(
            runner, "FROZEN_NATIVE_LANE_SHA256", self.digest
        ):
            result = runner._run_verified(self.command, self.native)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.splitlines(), self.command[1:] + ["HOME=unset"])

    def test_rejects_malformed_values_and_paths_before_launch(self):
        with patch.object(runner, "OUTPUT_DIR", self.output), patch.object(
            runner, "FROZEN_NATIVE_LANE_SHA256", self.digest
        ), patch.object(runner.subprocess, "run") as launch:
            for value in ("", "--unexpected", "bad\0value"):
                command = self.command.copy()
                command[2] = value
                with self.subTest(value=value), self.assertRaises(ValueError):
                    runner._run_verified(command, self.native)
            for value in ("relative.json", str(self.output.parent / "outside.json")):
                command = self.command.copy()
                command[-1] = value
                with self.subTest(path=value), self.assertRaises(ValueError):
                    runner._run_verified(command, self.native)
            launch.assert_not_called()

    def test_rejects_symlink_escape(self):
        link = self.output / "escape.json"
        link.symlink_to(self.output.parent / "outside.json")
        with patch.object(runner, "OUTPUT_DIR", self.output), patch.object(
            runner, "FROZEN_NATIVE_LANE_SHA256", self.digest
        ), patch.object(runner.subprocess, "run") as launch:
            command = [*self.command[:-1], str(link)]
            with self.assertRaisesRegex(ValueError, "inside the development output directory"):
                runner._run_verified(command, self.native)
            launch.assert_not_called()

    def test_timeout_propagates(self):
        with (
            patch.object(runner, "OUTPUT_DIR", self.output),
            patch.object(runner, "FROZEN_NATIVE_LANE_SHA256", self.digest),
            patch.object(runner.subprocess, "run", side_effect=subprocess.TimeoutExpired("synthetic", 86400)),
            self.assertRaises(subprocess.TimeoutExpired),
        ):
            runner._run_verified(self.command, self.native)


if __name__ == "__main__":
    unittest.main()
