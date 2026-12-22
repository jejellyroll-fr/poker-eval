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
                patch.object(runner, "OUTPUT_DIR", output_dir),
                patch.object(runner, "REPORT", report_path),
                patch.object(runner.subprocess, "run", side_effect=fake_run),
            ):
                result = runner.run_development(binary)
                self.assertEqual(len(calls), 4)
                self.assertEqual(result["development_context_count"], 4)
                self.assertFalse(result["validation_or_final_test_executed"])
                self.assertTrue(all(row["split"] == "development"
                                    for row in result["contexts"]))
                self.assertFalse(any("validation" in row["context_id"]
                                     or "final_test" in row["context_id"]
                                     for row in result["contexts"]))
                with self.assertRaises(FileExistsError):
                    runner.run_development(binary)
                self.assertEqual(len(calls), 4)


if __name__ == "__main__":
    unittest.main()
