import copy
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from ci.release_job_evidence import REQUIRED, STEPS, WORKFLOW_NAMES, api, verify

SHA = "a" * 40
TIME = "2027-01-02T00:00:00Z"


def example():
    workflows = {}
    for i, (filename, names) in enumerate(REQUIRED.items(), 1):
        run = {"id": i, "name": WORKFLOW_NAMES[filename], "run_attempt": 1, "head_sha": SHA, "event": "workflow_dispatch",
               "created_at": TIME, "status": "completed", "conclusion": "success"}
        jobs = [{"id": i * 100 + j, "name": name, "run_id": i, "run_attempt": 1,
                 "head_sha": SHA, "runner_id": 1, "status": "completed", "conclusion": "success",
                 "started_at": TIME, "completed_at": TIME, "successful_steps": list(STEPS[name])}
                for j, name in enumerate(names)]
        workflows[filename] = {"runs": [run], "jobs": jobs}
    return {"revision": SHA, "workflows": workflows}


class ReleaseJobEvidenceTest(unittest.TestCase):
    def test_api_executes_resolved_gh_path(self):
        workflow = next(iter(REQUIRED))
        path = f"actions/workflows/{workflow}/runs?head_sha={SHA}&per_page=100&page=1"
        executable = str(Path("/usr/bin/gh").resolve())
        with patch("ci.release_job_evidence.shutil.which", return_value=executable), \
                patch("ci.release_job_evidence.subprocess.run") as run:
            run.return_value.stdout = '{}'
            self.assertEqual(api("owner/repo", path), {})
            self.assertEqual(run.call_args.args[0], [executable, "api", f"repos/owner/repo/{path}"])

    def test_api_rejects_unexpected_endpoints_before_invoking_gh(self):
        path = f"actions/workflows/ci.yml/runs?head_sha={SHA}&per_page=100&page=1"
        with self.assertRaises(ValueError):
            api("owner/../repo", path)
        with self.assertRaises(ValueError):
            api("owner/repo", path + "&other=1")
        with self.assertRaises(ValueError):
            api("owner/repo", "../secrets")

    def test_requires_executed_steps_and_runner(self):
        evidence = example()
        self.assertTrue(verify(evidence)["passed"])
        for field, value in (("runner_id", 0), ("successful_steps", []),
                             ("conclusion", "skipped"), ("completed_at", "bad")):
            broken = copy.deepcopy(evidence)
            broken["workflows"]["ci.yml"]["jobs"][0][field] = value
            self.assertFalse(verify(broken)["passed"], field)

    def test_rejects_mixed_attempts_and_missing_jobs(self):
        evidence = example()
        evidence["workflows"]["ci.yml"]["jobs"][0]["run_attempt"] = 2
        with self.assertRaisesRegex(ValueError, "match"):
            verify(evidence)
        evidence = example()
        evidence["workflows"]["ci.yml"]["jobs"].pop()
        self.assertFalse(verify(evidence)["passed"])
        evidence["workflows"]["ci.yml"]["runs"][0]["event"] = "pull_request"
        with self.assertRaisesRegex(ValueError, "event"):
            verify(evidence)

    def test_pinned_candidate_snapshot_replays(self):
        path = Path(__file__).resolve().parents[1] / "docs/release-candidate-1.3.8-6fab91d7-job-gates.json"
        evidence = json.loads(path.read_text())
        self.assertEqual(verify(evidence), evidence["verification"])
        self.assertFalse(evidence["verification"]["passed"])
        self.assertEqual(evidence["revision"], "6fab91d77d10ce24851cacc0efa8d2af98551376")

    def test_ff47647f_job_snapshot_replays_failure(self):
        path = Path(__file__).resolve().parents[1] / "docs/release-candidate-1.3.8-ff47647f-job-gates-20270102.json"
        evidence = json.loads(path.read_text())
        result = verify(evidence)
        self.assertEqual(result, evidence["verification"])
        self.assertEqual(evidence["revision"], "ff47647fdffda482e301d91a86c670cac3022d90")
        self.assertFalse(result["passed"])
        sanitizer = evidence["workflows"]["infra-sanitizers.yml"]
        self.assertEqual(sanitizer["runs"][-1]["conclusion"], "failure")
        self.assertEqual(result["gates"]["infra-sanitizers.yml"]["jobs"]["ASan + UBSan (full suite)"], "not_passed")


if __name__ == "__main__":
    unittest.main()
