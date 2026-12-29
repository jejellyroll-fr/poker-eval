from pathlib import Path
import tempfile
import unittest

from research.runout_strategy_reports.campaign import campaign_targets
from benchmarks.solver.batch_orchestrator import load_campaign
from benchmarks.solver.test_batch_orchestrator import BatchFixture


class CampaignTests(unittest.TestCase):
    def test_validated_weights_and_explicit_board_bindings(self):
        # Reuse the synthetic campaign fixture. No solver is started.
        with tempfile.TemporaryDirectory() as temp:
            fixture = BatchFixture(Path(temp))
            fixture.write_spec("a", value=1, seed=1)
            fixture.write_spec("b", value=2, seed=2)
            path = fixture.write_campaign(jobs=[
                {"label": "a", "command_spec": "specs/a.json", "weight": 1},
                {"label": "b", "command_spec": "specs/b.json", "weight": 3}])
            campaign = load_campaign(path)
            bindings = {job.job_id: {"board": [0, 1, 2 + i], "game_sha256": job.game_sha256}
                        for i, job in enumerate(campaign.jobs)}
            targets, provenance = campaign_targets(path, bindings)
            self.assertEqual([targets[j.job_id][1] for j in campaign.jobs], [1, 3])
            self.assertEqual(provenance["campaign_manifest_sha256"], campaign.document_sha256)
            with self.assertRaises(ValueError):
                campaign_targets(path, {})
            bindings[campaign.jobs[0].job_id]["game_sha256"] = "wrong"
            with self.assertRaises(ValueError):
                campaign_targets(path, bindings)


if __name__ == "__main__":
    unittest.main()
