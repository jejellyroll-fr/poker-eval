"""Release workflow evidence must never promote missing or cancelled checks."""
import json
from pathlib import Path
import unittest

from ci.release_workflow_evidence import summarize

SHA = "a" * 40
TIME = "2026-12-30T12:00:00Z"


def run(id=1, name="macOS arm64", status="completed", conclusion="success", **extra):
    return dict(id=id, name=name, head_sha=SHA, run_attempt=1, created_at=TIME,
                updated_at=TIME, status=status, conclusion=conclusion,
                html_url="https://github.com/example/actions/runs/" + str(id), **extra)


def report(runs, required=("macOS arm64",)):
    return summarize(dict(total_count=len(runs), workflow_runs=runs), SHA, required, TIME)


class WorkflowEvidence(unittest.TestCase):
    def test_current_candidate_evidence_is_consistent(self):
        for prefix in ("release-candidate-1.3.7-0e9d140d", "release-candidate-1.3.8-bce149b3",
                       "release-candidate-1.3.8-a9b8efc6", "release-candidate-1.3.8-ac1f69df"):
            with self.subTest(prefix=prefix):
                self.check_candidate_evidence(prefix)

    def test_1_3_8_candidate_ships_the_badeucey_fix(self):
        root = Path(__file__).resolve().parents[1] / "docs"
        installed = json.loads((root / "release-candidate-1.3.8-bce149b3.json").read_text())
        self.assertEqual(installed["trial"]["version"], "1.3.8")
        self.assertEqual(installed["junit"]["modules"]["test_python_split_draw"], 7)
        self.assertEqual(installed["junit"]["test_cases"], 55)

    def check_candidate_evidence(self, prefix):
        root = Path(__file__).resolve().parents[1] / "docs"
        installed = json.loads((root / (prefix + ".json")).read_text())
        native = json.loads((root / (prefix + "-native.json")).read_text())
        workflows = json.loads((root / (prefix + "-workflows.json")).read_text())
        sha = installed["candidate_sha"]
        self.assertEqual(sha, native["candidate_sha"])
        self.assertEqual(sha, workflows["revision"])
        self.assertEqual(sha, installed["junit"]["binding"]["candidate_sha"])
        self.assertEqual(installed["trial"]["wheel_sha256"],
                         installed["junit"]["binding"]["wheel_sha256"])
        self.assertEqual((installed["junit"]["errors"], installed["junit"]["failures"]), (0, 0))
        self.assertTrue(native["copy_failure_control"]["detected"])
        self.assertFalse(native["copy_failure_control"]["archive_created"])
        self.assertEqual(native["portable_macos_dependencies"], "passed")
        replay = summarize(dict(total_count=len(workflows["runs"]), workflow_runs=workflows["runs"]),
                           sha, list(workflows["required_workflows"]), workflows["observed_at"])
        collection = workflows.pop("collection", None)
        if collection is not None:
            self.assertEqual(set(collection["counts"]), set(workflows["required_workflows"]))
            self.assertEqual(set(collection["workflow_files"]), set(collection["counts"]))
            self.assertEqual(sum(collection["counts"].values()), len(workflows["runs"]))
            for name, count in collection["counts"].items():
                self.assertEqual(count, sum(run["name"] == name for run in workflows["runs"]))
        self.assertEqual(replay, workflows)

    def test_only_completed_success_passes(self):
        self.assertTrue(report([run()])["workflow_gate_passed"])
        for status, conclusion in (("queued", None), ("completed", "cancelled"),
                                   ("completed", "skipped"), ("completed", "failure")):
            with self.subTest(status=status, conclusion=conclusion):
                self.assertFalse(report([run(status=status, conclusion=conclusion)])["workflow_gate_passed"])
        self.assertEqual(report([])["required_workflows"]["macOS arm64"]["verdict"], "missing")

    def test_rejects_mixed_incomplete_and_duplicate_evidence(self):
        wrong = run()
        wrong["head_sha"] = "b" * 40
        for rows in ([wrong], [run(), run()]):
            with self.assertRaises(ValueError):
                report(rows)
        with self.assertRaises(ValueError):
            summarize(dict(total_count=2, workflow_runs=[run()]), SHA, ("macOS arm64",), TIME)
        with self.assertRaises(ValueError):
            summarize(dict(total_count=0, workflow_runs=[]), SHA, (), TIME)

    def test_installed_candidate_evidence_is_bound_to_trial(self):
        path = Path(__file__).resolve().parents[1] / "docs/release-candidate-1.3.7-128280f1.json"
        evidence = json.loads(path.read_text())
        trial, junit = evidence["trial"], evidence["junit"]
        binding = junit["binding"]
        self.assertEqual(evidence["candidate_sha"], trial["candidate_sha"])
        self.assertEqual(evidence["candidate_sha"], binding["candidate_sha"])
        for field in ("wheel", "wheel_sha256", "extension_sha256", "extension_path", "wrapper_path"):
            self.assertEqual(trial[field], binding[field])
        self.assertEqual(binding["junit_sha256"], junit["sha256"])
        self.assertEqual((binding["pytest_exit_code"], junit["errors"], junit["failures"]), (0, 0, 0))
        cases = evidence["baseline_comparison"]["cases"]
        self.assertEqual(len(cases), junit["test_cases"])
        self.assertEqual(len({(c["class"], c["name"]) for c in cases}), len(cases))
        self.assertEqual(len(junit["modules"]), 6)
        self.assertEqual(len(junit["skipped"]), 1)

    def test_native_rehearsal_preserves_profile_results(self):
        root = Path(__file__).resolve().parents[1] / "docs"
        native = json.loads((root / "release-candidate-1.3.7-128280f1-native.json").read_text())
        trial = json.loads((root / "release-candidate-1.3.7-128280f1.json").read_text())
        self.assertEqual(native["candidate_sha"], trial["candidate_sha"])
        self.assertTrue(native["copy_failure_injection_detected"])
        for profile in native["profiles"].values():
            self.assertRegex(profile["archive_sha256"], r"^[0-9a-f]{64}$")
            self.assertGreater(profile["archive_members"], 0)
            self.assertEqual((profile["extracted_pokenum_exit_code"], profile["notice_check_exit_code"]), (0, 0))
        release = native["profiles"]["release"]
        experiment = native["profiles"]["portable_experiment"]
        self.assertEqual(release["strict_portability_exit_code"], 1)
        self.assertEqual(experiment["strict_portability_exit_code"], 0)
        self.assertIn("-DENABLE_OPENMP=OFF", experiment["cmake_flags"])
        self.assertIn("-DENABLE_ZSTD=OFF", experiment["cmake_flags"])
        self.assertIn("-DPE_SDL2_LIBRARY=OFF", experiment["cmake_flags"])

    def test_pinned_snapshot_replays(self):
        for filename, revision in (
            ("release-candidate-1.3.7-b9ba12e1-workflows.json", "b9ba12e12048e3158b40b32e38504ec363a6e620"),
            ("release-candidate-1.3.7-00f07d91-workflows-20261231.json", "00f07d9144101999089d35fd5131d58bd898067f"),
            ("release-candidate-1.3.7-00f07d91-workflows-retry.json", "00f07d9144101999089d35fd5131d58bd898067f"),
            ("release-candidate-1.3.7-00f07d91-workflows-20270101.json", "00f07d9144101999089d35fd5131d58bd898067f"),

            ("release-candidate-1.3.7-00f07d91-workflows-final-20261231.json", "00f07d9144101999089d35fd5131d58bd898067f"),
        ):
            with self.subTest(filename=filename):
                path = Path(__file__).resolve().parents[1] / "docs" / filename
                snapshot = json.loads(path.read_text())
                self.assertEqual(snapshot["revision"], revision)
                runs = snapshot["runs"]
                count = (snapshot.pop("api_total_count") if filename.endswith("20270101.json")
                         else snapshot.pop("api_total_count", len(runs)))
                self.assertEqual(count, len(runs))
                replay = summarize(dict(total_count=count, workflow_runs=runs), revision,
                                   list(snapshot["required_workflows"]), snapshot["observed_at"])
                self.assertEqual(replay, snapshot)
                self.assertFalse(replay["workflow_gate_passed"])

    def test_macos_retry_is_pending(self):
        path = Path(__file__).resolve().parents[1] / "docs/release-candidate-1.3.7-00f07d91-workflows-retry.json"
        snapshot = json.loads(path.read_text())
        gate = snapshot["required_workflows"]["macOS arm64"]
        run = next(r for r in snapshot["runs"] if r["id"] == gate["run_id"])
        self.assertEqual(run["run_attempt"], 2)
        self.assertEqual(gate["verdict"], "pending")
        self.assertFalse(snapshot["workflow_gate_passed"])

    def test_macos_retry_cancelled_before_steps(self):
        root = Path(__file__).resolve().parents[1] / "docs"
        workflow = json.loads((root / "release-candidate-1.3.7-00f07d91-workflows-final-20261231.json").read_text())
        jobs = json.loads((root / "release-candidate-1.3.7-00f07d91-macos-jobs-attempt2.json").read_text())
        gate = workflow["required_workflows"]["macOS arm64"]
        self.assertEqual(jobs["revision"], workflow["revision"])
        self.assertEqual(jobs["run_id"], gate["run_id"])
        run = next(r for r in workflow["runs"] if r["id"] == jobs["run_id"])
        self.assertEqual(jobs["attempt"], run["run_attempt"])
        self.assertEqual(gate["verdict"], "not_passed")
        self.assertEqual(jobs["total_count"], len(jobs["jobs"]))
        self.assertEqual({j["name"] for j in jobs["jobs"]},
                         {"Native Tests (arm64)", "CMake Release (arm64)", "Wheel (arm64)"})
        self.assertTrue(all(j["conclusion"] == "cancelled" and j["step_count"] == 0
                            for j in jobs["jobs"]))

    def test_newer_attempt_and_ambiguity(self):
        older, newer = run(), run(id=2, conclusion="cancelled")
        newer["created_at"] = "2026-12-30T13:00:00Z"
        self.assertFalse(report([newer, older])["workflow_gate_passed"])
        newer["created_at"] = TIME
        self.assertEqual(report([older, newer])["required_workflows"]["macOS arm64"]["verdict"],
                         "ambiguous")


if __name__ == "__main__":
    unittest.main()
