import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from research.discounted_deep_cfr import transfer_plo4 as transfer


FIXTURE = Path(__file__).resolve().parents[1] / "sequence_form/fixtures/plo4_transfer_v1.json"


class TransferTest(unittest.TestCase):
    def test_split_and_frozen_policy_certification(self):
        manifest, fixture_hash = transfer.load_manifest(FIXTURE)
        with patch.object(transfer, "run", wraps=transfer.run) as training:
            result = transfer.experiment(manifest, fixture_hash, "predictive", "learned", 2, 2, 3)
        self.assertEqual(training.call_count, 1)
        source_game = training.call_args.args[0]
        self.assertEqual(tuple(manifest["boards"]["source"]), source_game.game.board_cards)
        self.assertEqual([e["name"] for e in result["evaluations"]],
                         ["source", "board-heldout-a", "board-heldout-b", "ranges-heldout-a",
                          "ranges-heldout-b", "both-heldout-a", "both-heldout-b"])
        snapshot = {"fixture_sha256": fixture_hash, "runs": [result]}
        self.assertEqual(transfer.audit(snapshot, manifest, fixture_hash), 7)
        broken = copy.deepcopy(snapshot)
        broken["runs"][0]["evaluations"][1]["policy"][0]["actions"][0]["probability"] += 0.1
        with self.assertRaisesRegex(ValueError, "policy hash mismatch"):
            transfer.audit(broken, manifest, fixture_hash)

    def test_duplicate_heldout_board_rejected(self):
        import json

        manifest, _ = transfer.load_manifest(FIXTURE)
        manifest["boards"]["heldout-a"] = manifest["boards"]["source"]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fixture.json"
            path.write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, "held-out board duplicates source"):
                transfer.load_manifest(path)


if __name__ == "__main__":
    unittest.main()
