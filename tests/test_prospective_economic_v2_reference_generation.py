import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / (
    "research/strategy_generalization/"
    "run_prospective_economic_v2_reference_generation.py"
)
SPEC = importlib.util.spec_from_file_location("prospective_economic_v2_reference", MODULE)
reference = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(reference)


class ProspectiveEconomicV2ReferenceGenerationTests(unittest.TestCase):
    def test_reference_launch_uses_private_verified_bytes_and_development_only(self):
        contexts = [{
            "context_id": "development-positive-1", "coverage_expectation": "positive",
            "board": "AsKhQdJcTs", "range0": "AcAdQcQd:1", "range1": "2c2d5c6d:1",
            "pot": 10, "stack": 20, "invested": [0, 0], "big_blind": 1,
            "min_raise": 1, "first_to_act": 0, "bet_fractions": [0.5], "seed": 1,
            "solver": {"iterations": 1, "exploitability_interval": 1, "algorithm": "cfr"},
        }]
        native_bytes = b"verified native bytes"
        digest = hashlib.sha256(native_bytes).hexdigest()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            binary = root / "untrusted-path"
            binary.write_bytes(native_bytes)
            protocol = root / "protocol.json"
            protocol.write_text(json.dumps({"context_manifest": [{
                "context_id": contexts[0]["context_id"], "range_spec_sha256": "test",
            }]}), encoding="utf-8")
            calls = []

            def fake_run(command, **kwargs):
                executable = Path(command[0])
                calls.append(executable)
                self.assertNotEqual(executable, binary)
                self.assertEqual(executable.read_bytes(), native_bytes)
                self.assertEqual(executable.stat().st_mode & 0o777, 0o700)
                self.assertIs(kwargs["shell"], False)
                arguments = dict(zip(command[1::2], command[2::2]))
                for flag in ("--tree-manifest", "--frozen-strategy", "--output"):
                    Path(arguments[flag]).write_text("{}\n", encoding="utf-8")
                return type("Completed", (), {"returncode": 0, "stderr": ""})()

            with (
                patch.object(reference, "_read_frozen_generation", return_value=(
                    {}, contexts, {"native_lane_binary_sha256": digest})),
                patch.object(reference, "FROZEN_NATIVE_LANE_SHA256", digest),
                patch.object(reference, "PROTOCOL", protocol),
                patch.object(reference, "OUTPUT_DIR", root / "outputs"),
                patch.object(reference, "REPORT", root / "report.json"),
                patch.object(reference.subprocess, "run", side_effect=fake_run),
            ):
                result = reference.run_development_references(binary)
            self.assertEqual(len(calls), 1)
            self.assertFalse(calls[0].exists())
            self.assertFalse(result["validation_or_final_test_executed"])
            self.assertFalse(result["candidate_economic_ev_computed"])
            self.assertEqual(result["contexts"][0]["split"], "development")

    def test_unmatched_caller_binary_is_rejected_before_subprocess(self):
        with tempfile.TemporaryDirectory() as temporary:
            binary = Path(temporary) / "untrusted-lane"
            binary.write_bytes(b"not the preregistered native executable")
            with (
                patch.object(reference.subprocess, "run") as native_run,
                self.assertRaisesRegex(ValueError, "does not match the frozen SHA-256"),
            ):
                reference._verified_inputs(binary)
            native_run.assert_not_called()

    def test_generation_binds_runner_and_native_binary_identities(self):
        protocol, _, identities = reference._read_frozen_generation()
        generation = protocol["reference_generation"]
        self.assertEqual(generation["generation_id"], reference.GENERATION_ID)
        self.assertEqual(generation["runner_source_sha256"], identities["runner_source_sha256"])
        self.assertEqual(generation["native_lane_binary_sha256"], reference.FROZEN_NATIVE_LANE_SHA256)
        self.assertEqual(identities["fixture_sha256"], reference.FROZEN_FIXTURE_SHA256)
        self.assertFalse(generation["validation_or_final_contexts_permitted"])
        self.assertFalse(generation["candidate_economic_ev_permitted"])


if __name__ == "__main__":
    unittest.main()
