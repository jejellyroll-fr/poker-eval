import importlib.util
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
