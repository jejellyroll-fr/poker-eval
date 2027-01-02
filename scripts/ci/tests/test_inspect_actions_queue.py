import datetime
import importlib.util
import unittest
from pathlib import Path
from unittest import mock

SPEC = importlib.util.spec_from_file_location(
    "inspect_actions_queue", Path(__file__).resolve().parents[1] / "inspect_actions_queue.py")
queue = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(queue)


class QueueSnapshotTest(unittest.TestCase):
    def test_queued_started_at_is_not_runner_evidence(self):
        observed = datetime.datetime(2027, 1, 2, 1, tzinfo=datetime.timezone.utc)
        run = {"id": 1, "name": "CI", "status": "queued", "head_sha": "abc",
               "created_at": "2027-01-02T00:00:00Z"}
        job = {"id": 2, "name": "build", "status": "queued", "runner_id": 0,
               "created_at": "2027-01-02T00:00:00Z", "started_at": "2027-01-02T00:00:00Z"}
        result = queue.summarize_run(run, [job], observed)
        self.assertEqual(result["age_since_created_seconds"], 3600)
        self.assertFalse(result["jobs"][0]["runner_assigned"])
        self.assertEqual(result["jobs"][0]["step_count"], 0)
        self.assertEqual(result["jobs"][0]["status"], "queued")

    def test_snapshot_bounds_sample_and_validates_input(self):
        def fake_fetch(repo, path):
            if "status=queued" in path:
                return {"total_count": 110, "workflow_runs": [{"name": "CI"}] * 100}
            if "status=in_progress" in path:
                return {"total_count": 3}
            raise AssertionError(path)

        with mock.patch.object(queue, "fetch", side_effect=fake_fetch):
            result = queue.snapshot("owner/repo", [], limit=5)
            self.assertEqual(result["queued_sample_by_workflow"], {"CI": 5})
            self.assertEqual(result["in_progress_run_total"], 3)
            with self.assertRaises(ValueError):
                queue.snapshot("../bad/repo", [], 1)


if __name__ == "__main__":
    unittest.main()
