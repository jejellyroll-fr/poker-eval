import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "research/strategy_generalization/run_prospective_economic_v2_development.py"
SPEC = importlib.util.spec_from_file_location("prospective_economic_v2_runner", MODULE)
runner = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(runner)


class ProspectiveEconomicDevelopmentRunnerTests(unittest.TestCase):
    def test_verified_launcher_stages_only_pinned_bytes_without_shell(self):
        native_bytes = b"verified native executable"
        digest = hashlib.sha256(native_bytes).hexdigest()
        staged = []

        def fake_run(argv, **kwargs):
            self.assertEqual(argv[0], "pe-plo4-lane-a")
            executable = Path(kwargs["executable"])
            staged.append(executable)
            self.assertEqual(executable.read_bytes(), native_bytes)
            self.assertEqual(executable.stat().st_mode & 0o777, 0o700)
            self.assertEqual(executable.name, "pe-plo4-lane-a")
            self.assertEqual(argv[1:], arguments)
            self.assertIs(kwargs["shell"], False)
            return object()

        arguments = []
        for option in runner.NATIVE_OPTIONS:
            value = (str(runner.OUTPUT_DIR / "context.json")
                     if option in ("--tree-manifest", "--frozen-strategy", "--output")
                     else "AsKhQdJcTs")
            arguments.extend((option, value))
        command = ["untrusted-original-path", *arguments]
        with (
            patch.object(runner, "FROZEN_NATIVE_LANE_SHA256", digest),
            patch.object(runner.subprocess, "run", side_effect=fake_run) as native_run,
        ):
            runner._run_verified(command, native_bytes)
            self.assertFalse(staged[0].exists())
            with self.assertRaisesRegex(ValueError, "frozen reference-generation SHA-256"):
                runner._run_verified(command, b"modified executable")
            with self.assertRaisesRegex(ValueError, "fixed development invocation"):
                runner._run_verified(command[:-2], native_bytes)
            with self.assertRaisesRegex(ValueError, "inside the development output directory"):
                runner._run_verified([*command[:-1], "/tmp/outside.json"], native_bytes)
            self.assertEqual(native_run.call_count, 1)

    def _write_frozen_generation(self, root, fixture, protocol, binary):
        fixture_bytes = fixture.read_bytes()
        protocol_bytes = protocol.read_bytes()
        generation = {
            "schema": "pe-555-economic-native-reference-generation/v1",
            "generation_id": "prospective-economic-v2-development-reference-r1",
            "status": "FROZEN_BEFORE_REFERENCE_RUN",
            "parent_protocol_sha256": hashlib.sha256(protocol_bytes).hexdigest(),
            "fixture_sha256": hashlib.sha256(fixture_bytes).hexdigest(),
            "native_lane_binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        }
        document = {
            "schema": "pe-555-prospective-economic-protocol/v2",
            "reference_generation": generation,
        }
        generation_path = root / "reference-generation.json"
        generation_path.write_text(json.dumps(document, sort_keys=True) + "\n",
                                   encoding="utf-8")
        return generation_path, hashlib.sha256(generation_path.read_bytes()).hexdigest(), \
            generation["native_lane_binary_sha256"]

    def test_checked_in_generation_pins_the_declared_native_lane(self):
        generation_bytes = runner.REFERENCE_GENERATION.read_bytes()
        generation = json.loads(generation_bytes)["reference_generation"]
        self.assertEqual(hashlib.sha256(generation_bytes).hexdigest(),
                         runner.FROZEN_REFERENCE_GENERATION_SHA256)
        self.assertEqual(generation["native_lane_binary_sha256"],
                         runner.FROZEN_NATIVE_LANE_SHA256)

    def test_only_development_contexts_are_run_and_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture = root / "fixture.json"
            protocol = root / "protocol.json"
            output_dir = root / "outputs"
            report_path = root / "run.json"
            binary = root / "lane-a"
            binary.write_bytes(b"mock native lane")
            fixture.write_bytes(runner.FIXTURE.read_bytes())
            protocol.write_bytes(runner.PROTOCOL.read_bytes())
            generation_path, generation_hash, binary_hash = self._write_frozen_generation(
                root, fixture, protocol, binary
            )

            calls = []

            def fake_run(command, **_kwargs):
                calls.append(command)
                arguments = dict(zip(command[1::2], command[2::2]))
                Path(arguments["--tree-manifest"]).write_text("{}\n", encoding="utf-8")
                Path(arguments["--frozen-strategy"]).write_text("{}\n", encoding="utf-8")
                Path(arguments["--output"]).write_text(json.dumps({
                    "progress": {"iteration": 100, "complete": True},
                    "metrics": {
                        "nash_conv": 0.0,
                        "exploitability_chips": 0.0,
                        "br_gap": [0.0, 0.0],
                        "br_mode": "exact",
                        "guarantee": "nash",
                    },
                }) + "\n", encoding="utf-8")
                return type("Completed", (), {"returncode": 0, "stderr": ""})()

            with (
                patch.object(runner, "FIXTURE", fixture),
                patch.object(runner, "PROTOCOL", protocol),
                patch.object(runner, "REFERENCE_GENERATION", generation_path),
                patch.object(runner, "OUTPUT_DIR", output_dir),
                patch.object(runner, "REPORT", report_path),
                patch.object(runner, "FROZEN_REFERENCE_GENERATION_SHA256", generation_hash),
                patch.object(runner, "FROZEN_NATIVE_LANE_SHA256", binary_hash),
                patch.object(runner.subprocess, "run", side_effect=fake_run),
            ):
                result = runner.run_development(binary)
                self.assertEqual(len(calls), 4)
                self.assertEqual(result["development_context_count"], 4)
                self.assertEqual(result["native_lane_binary_sha256"], binary_hash)
                self.assertEqual(result["reference_generation_sha256"], generation_hash)
                self.assertFalse(result["validation_or_final_test_executed"])
                self.assertTrue(all(row["split"] == "development"
                                    for row in result["contexts"]))
                for row in result["contexts"]:
                    self.assertEqual(row["command"][0], "<native-lane-a>")
                    self.assertTrue(all(
                        value.startswith("<output>/")
                        for flag, value in zip(row["command"][1::2], row["command"][2::2])
                        if flag in ("--tree-manifest", "--frozen-strategy", "--output")
                    ))
                self.assertFalse(any("validation" in row["context_id"]
                                     or "final_test" in row["context_id"]
                                     for row in result["contexts"]))
                with self.assertRaises(FileExistsError):
                    runner.run_development(binary)
                self.assertEqual(len(calls), 4)

    def test_alternate_executable_path_and_content_are_rejected_before_launch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output_dir = root / "outputs"
            report_path = root / "run.json"
            alternate_binary = root / "alternate" / "lane-a"
            alternate_binary.parent.mkdir()
            alternate_binary.write_bytes(b"different executable content")

            with (
                patch.object(runner, "OUTPUT_DIR", output_dir),
                patch.object(runner, "REPORT", report_path),
                patch.object(runner.subprocess, "run") as native_run,
            ):
                with self.assertRaisesRegex(ValueError, "frozen reference-generation SHA-256"):
                    runner.run_development(alternate_binary)
                native_run.assert_not_called()
                self.assertFalse(output_dir.exists())
                self.assertFalse(report_path.exists())

    def test_modified_fixture_is_rejected_before_launch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture = root / "fixture.json"
            fixture.write_bytes(runner.FIXTURE.read_bytes() + b" ")
            output_dir = root / "outputs"
            report_path = root / "report.json"
            with (
                patch.object(runner, "FIXTURE", fixture),
                patch.object(runner, "OUTPUT_DIR", output_dir),
                patch.object(runner, "REPORT", report_path),
                patch.object(runner.subprocess, "run") as native_run,
            ):
                with self.assertRaisesRegex(ValueError, "fixture hash does not match"):
                    runner.run_development(root / "unused-binary")
                native_run.assert_not_called()
                self.assertFalse(output_dir.exists())
                self.assertFalse(report_path.exists())

    def test_incompatible_investments_are_rejected_before_output_creation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture = json.loads(runner.FIXTURE.read_bytes())
            contexts = [row for row in fixture["contexts"] if row["split"] == "development"]
            contexts[-1]["invested"] = [0, 1]
            fixture_path = root / "fixture.json"
            fixture_path.write_text(json.dumps(fixture), encoding="utf-8")
            fixture_hash = hashlib.sha256(fixture_path.read_bytes()).hexdigest()
            protocol = json.loads(runner.PROTOCOL.read_bytes())
            protocol["fixture_sha256"] = fixture_hash
            protocol_path = root / "protocol.json"
            protocol_path.write_text(json.dumps(protocol), encoding="utf-8")
            protocol_hash = hashlib.sha256(protocol_path.read_bytes()).hexdigest()
            reference = json.loads(runner.REFERENCE_GENERATION.read_bytes())
            reference["reference_generation"]["fixture_sha256"] = fixture_hash
            reference["reference_generation"]["parent_protocol_sha256"] = protocol_hash
            reference_path = root / "reference.json"
            lane = root / "lane"
            lane.write_bytes(b"test native bytes")
            lane_hash = hashlib.sha256(lane.read_bytes()).hexdigest()
            reference["reference_generation"]["native_lane_binary_sha256"] = lane_hash
            reference_path.write_text(json.dumps(reference), encoding="utf-8")
            reference_hash = hashlib.sha256(reference_path.read_bytes()).hexdigest()
            output, report = root / "output", root / "report.json"
            with (
                patch.multiple(runner, FIXTURE=fixture_path, PROTOCOL=protocol_path,
                               REFERENCE_GENERATION=reference_path,
                               FROZEN_FIXTURE_SHA256=fixture_hash,
                               FROZEN_PROTOCOL_SHA256=protocol_hash,
                               FROZEN_REFERENCE_GENERATION_SHA256=reference_hash,
                               FROZEN_NATIVE_LANE_SHA256=lane_hash,
                               OUTPUT_DIR=output, REPORT=report),
                patch.object(runner, "_run_verified") as launch,
                self.assertRaisesRegex(ValueError, "equal investments"),
            ):
                runner.run_development(lane)
            launch.assert_not_called()
            self.assertFalse(output.exists())
            self.assertFalse(report.exists())


if __name__ == "__main__":
    unittest.main()
