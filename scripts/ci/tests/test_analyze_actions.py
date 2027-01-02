#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline tests of scripts/ci/analyze_actions.py on a synthetic data set."""

import argparse
import contextlib
import importlib.util
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures" / "analyze_actions"
SPEC = importlib.util.spec_from_file_location(
    "analyze_actions", HERE.parent / "analyze_actions.py")
aa = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(aa)


def load_report():
    return aa.analyze(FIXTURES)


class FetchSafetyTest(unittest.TestCase):
    def test_a_full_last_page_is_an_error(self):
        api = aa.Api("o/r", 50)
        api.get = lambda path, **params: [{}] * 100
        with self.assertRaisesRegex(SystemExit, "truncated"):
            list(api.paged("actions/runs", None, max_pages=3))

    def test_a_directory_takes_one_selection(self):
        args = argparse.Namespace(**dict.fromkeys(aa.SELECTION, 1))
        with tempfile.TemporaryDirectory() as tmp:
            aa.check_selection(Path(tmp), args)
            aa.check_selection(Path(tmp), args)
            args.since = 2
            with self.assertRaisesRegex(SystemExit, "another selection"):
                aa.check_selection(Path(tmp), args)
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "runs.jsonl").write_text("")
            with self.assertRaisesRegex(SystemExit, "unknown selection"):
                aa.check_selection(Path(tmp), args)

    def test_pull_requests_on_one_commit_stay_apart(self):
        runs = [{"id": i, "head_sha": "s", "event": "pull_request", "head_branch": "same",
                 "pull_request_numbers": [i]} for i in (1, 2)]
        self.assertEqual(len(aa.group_sets(runs)), 2)
        runs[1]["pull_request_numbers"] = [1]
        self.assertEqual(len(aa.group_sets(runs)), 1)
        runs[1]["pull_request_numbers"] = [1, 2]
        self.assertEqual(len(aa.group_sets(runs)), 2)

    def test_a_dropped_job_ends_the_set_without_costing_compute(self):
        def job(number, runner, end):
            return {"id": number, "run_id": 1, "run_attempt": 1,
                    "name": f"job {number}", "status": "completed",
                    "conclusion": "success" if runner else "cancelled",
                    "created_at": "2026-01-01T10:00:00Z",
                    "started_at": "2026-01-01T10:00:00Z",
                    "completed_at": end, "runner_id": runner,
                    "runner_name": "r" if runner else "", "labels": [],
                    "steps": []}
        result = aa.analyze_set([{
            "id": 1, "path": ".github/workflows/ci.yml", "event": "pull_request",
            "head_sha": "s", "head_branch": "b", "conclusion": "cancelled",
            "run_attempt": 1, "created_at": "2026-01-01T10:00:00Z",
            "jobs": [job(1, 7, "2026-01-01T10:30:00Z"),
                     job(2, 0, "2026-01-01T12:00:00Z")]}])
        self.assertEqual(result["duration_s"], 7200)
        self.assertEqual(result["compute_s"], 1800)


class WindowTest(unittest.TestCase):
    def listing_filters(self, *extra):
        """The filters a branch fetch sends when listing runs."""
        seen = []

        class Api:
            calls = 0

            def __init__(self, *_):
                pass

            def paged(self, path, key, **params):
                seen.append(params)
                return iter(())

        with tempfile.TemporaryDirectory() as out, \
                mock.patch.object(aa, "Api", Api), \
                contextlib.redirect_stderr(io.StringIO()):
            aa.main(["fetch", "--repo", "o/r", "--out", out,
                                  "--branch", "b", *extra])
        return seen

    def test_no_dates_means_no_created_filter(self):
        self.assertEqual(self.listing_filters(), [{"branch": "b"}])

    def test_dates_become_a_window(self):
        self.assertEqual(
            self.listing_filters("--since", "2026-01-01", "--until", "2026-01-02"),
            [{"branch": "b", "created": "2026-01-01..2026-01-02"}])

    def test_one_date_or_a_sample_without_dates_is_refused(self):
        for extra in (["--since", "2026-01-01"], ["--schedule", "1"]):
            with self.assertRaises(SystemExit), \
                    contextlib.redirect_stderr(io.StringIO()):
                aa.main(
                    ["fetch", "--repo", "o/r", "--out", "unused", *extra])


class AnalyzeFixtureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = load_report()
        cls.sets = {s["head_sha"][0]: s for s in cls.report["sets"]}

    def test_job_states_are_distinct(self):
        self.assertEqual(self.sets["a"]["job_states"],
                         {"ran": 8, "skipped": 1})
        self.assertEqual(self.sets["a"]["runnable_jobs"], 8)
        self.assertEqual(self.sets["b"]["job_states"], {"no_runner": 2})

    def test_job_without_runner_is_not_compute_time(self):
        self.assertEqual(self.sets["b"]["compute_s"], 0)
        self.assertEqual(self.sets["b"].get("queue_s", []), [])
        group = self.report["groups"]["pull_request/cancelled"]
        self.assertEqual(group["no_runner_rate"], 1.0)
        self.assertEqual(group["run_cancellation_rate"], 1.0)

    def test_compute_by_os(self):
        by_os = self.sets["a"]["compute_s_by_os"]
        self.assertEqual(by_os["linux-x64"], (6 + 4 + 4 + 10) * 60)
        self.assertEqual(by_os["linux-arm64"], 600)
        self.assertEqual(by_os["windows"], (17 + 8) * 60)
        self.assertEqual(by_os["macos-intel"], 1200)

    def test_time_to_required_and_critical_check(self):
        green = self.sets["a"]
        self.assertTrue(green["required_ok"])
        self.assertEqual(green["class"], "all_success")
        self.assertEqual(green["time_to_required_s"], 20 * 60)
        self.assertEqual(green["last_required"], "Windows MSVC")
        self.assertEqual(green["last_required_queue_s"], 180)
        self.assertEqual(green["last_required_exec_s"], 17 * 60)
        # The optional macOS leg ends later than the last required check.
        self.assertEqual(green["duration_s"], 30 * 60)

    def test_missing_required_check_gives_no_timing(self):
        self.assertFalse(self.sets["b"]["required_ok"])
        self.assertIsNone(self.sets["b"]["time_to_required_s"])

    def test_comparison_cohort_excludes_incomplete_sets(self):
        cohort = self.report["groups"]["pull_request/observed_complete_first_attempt"]
        self.assertEqual(cohort["n_sets"], 1)
        self.assertEqual(self.sets["a"]["comparison_exclusions"], [])
        self.assertIn("run_not_successful", self.sets["b"]["comparison_exclusions"])

    def test_revision_bound_inventory_cohort(self):
        row = {"head_sha": "a" * 40, "event": "pull_request", "head_branch": "topic/a",
               "pull_request_number": 1, "rules_revision": "c" * 40,
               "workflows": ["ci.yml", "cmake.yml", "infra-sanitizers.yml"]}
        manifest = {"schema": "actions-workflow-inventory/v1", "sets": [row]}
        report = aa.analyze(FIXTURES, manifest)
        self.assertEqual(report["groups"]["pull_request/inventory_matched_first_attempt"]["n_sets"], 1)
        self.assertEqual(report["sets"][0]["workflow_inventory"]["status"], "matched")
        self.assertEqual(report["sets"][1]["workflow_inventory"]["status"], "unverified")
        row["workflows"].append("missing.yml")
        report = aa.analyze(FIXTURES, manifest)
        self.assertEqual(report["groups"]["pull_request/inventory_matched_first_attempt"]["n_sets"], 0)
        self.assertEqual(report["sets"][0]["workflow_inventory"]["missing"], ["missing.yml"])
        row["head_sha"] = "d" * 40
        report = aa.analyze(FIXTURES, manifest)
        self.assertEqual(report["workflow_inventory_unobserved"][0]["head_sha"], "d" * 40)

    def test_inventory_rejects_ambiguous_or_invalid_evidence(self):
        expected = ("c" * 40, {"ci.yml"})
        runs = [{"path": ".github/workflows/ci.yml"}, {"path": ".github/workflows/ci.yml"},
                {"path": "elsewhere/ci.yml"}]
        result = aa.reconcile_workflows(runs, expected)
        self.assertEqual(result["duplicate_workflows"], ["ci.yml"])
        self.assertEqual(result["unexpected"], ["?"])
        self.assertEqual(result["status"], "mismatch")
        row = {"head_sha": "a" * 40, "rules_revision": "c" * 40, "event": "push",
               "head_branch": "master", "workflows": ["ci.yml"]}
        for rows in ([row, row], [dict(row, rules_revision="master")],
                     [dict(row, workflows=["ci.yml", "ci.yml"])], [None]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                aa.workflow_inventory_index({"schema": "actions-workflow-inventory/v1", "sets": rows})

    def test_step_categories_and_unclassified_total(self):
        steps = self.sets["a"]["step_s"]
        self.assertEqual(steps["build"], (3 + 10) * 60)
        self.assertEqual(steps["test"], (2 + 10) * 60)
        self.assertEqual(steps["unclassified"], 600)

    def test_compiling_jobs_slowest_steps_and_concurrency(self):
        self.assertEqual(self.sets["a"]["compiling_jobs"], 2)
        self.assertEqual(self.report["slowest_steps"][0]["median_min"], 10.0)
        self.assertEqual(self.report["peak_concurrency"],
                         {"all": 7, "macos": 1})

    def test_job_tables_ignore_push_runs(self):
        push = json.loads((FIXTURES / "runs.jsonl").read_text().split("\n")[0])
        push.update(id=99, event="push", head_sha="c" * 40)
        step = push["jobs"][0]["steps"][3]
        step["completed_at"] = "2026-01-05T10:55:00Z"
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "runs.jsonl").write_text(
                (FIXTURES / "runs.jsonl").read_text() + json.dumps(push) + "\n")
            report = aa.analyze(tmp)
        self.assertEqual(report["slowest_steps"],
                         self.report["slowest_steps"])
        self.assertEqual(report["config_timings"],
                         self.report["config_timings"])

    def test_cancellation_cluster_and_annotation(self):
        cluster = self.report["cancel_clusters"][0]
        self.assertEqual(cluster["cancelled_jobs"], 2)
        self.assertEqual(cluster["cancelled_jobs_without_runner"], 2)
        self.assertEqual(cluster["median_age_min"], 40.0)
        self.assertEqual(self.report["cancel_annotations"],
                         {"cancel request by a user or token": 1})

    def test_report_is_deterministic_and_renders(self):
        again = load_report()
        self.assertEqual(json.dumps(again, sort_keys=True),
                         json.dumps(self.report, sort_keys=True))
        text = aa.to_markdown(self.report)
        self.assertIn("pull_request/all_success (n=1", text)
        self.assertIn("cmake.yml :: Windows MSVC", text)


class HelperTest(unittest.TestCase):
    def test_invalid_intervals_and_empty_cohort_are_explicit(self):
        self.assertIsNone(aa.seconds("2026-01-05T10:05:00Z", "2026-01-05T10:00:00Z"))
        self.assertIsNone(aa.seconds("invalid", "2026-01-05T10:00:00Z"))
        report = load_report()
        report["groups"]["pull_request/observed_complete_first_attempt"] = {"n_sets": 0}
        self.assertIn("No comparable observations.", aa.to_markdown(report))

    def test_comparison_requires_measured_successful_first_attempt(self):
        start, end = "2026-01-05T10:00:00Z", "2026-01-05T10:05:00Z"
        jobs = [{"id": i, "name": name, "status": "completed",
                 "conclusion": "success", "runner_id": i + 1,
                 "run_id": 1, "run_attempt": 1, "created_at": start,
                 "started_at": start, "completed_at": end,
                 "steps": [{"name": "Build", "conclusion": "success", "started_at": start,
                            "completed_at": end}]}
                for i, name in enumerate(aa.REQUIRED_CHECKS)]
        run = {"id": 1, "head_sha": "a", "event": "pull_request",
               "created_at": start, "status": "completed", "conclusion": "success",
               "run_attempt": 1, "pull_request_numbers": [1], "jobs": jobs}

        def exclusions():
            return aa.comparison_exclusions([run], aa.analyze_set([run]))

        self.assertEqual(exclusions(), [])
        duplicate = dict(jobs[0], id=98, runner_id=98, runner_name="other")
        jobs.append(duplicate)
        result = aa.analyze_set([run])
        self.assertFalse(result["required_ok"])
        self.assertEqual(result["ambiguous_required_checks"], [jobs[0]["name"]])
        self.assertIn("ambiguous_required_check_names", exclusions())
        duplicate["conclusion"] = "failure"
        self.assertFalse(aa.analyze_set([run])["required_ok"])
        jobs.pop()
        jobs[0]["conclusion"] = "failure"
        retry = dict(jobs[0], id=97, run_attempt=2, conclusion="success",
                     started_at=end, completed_at="2026-01-05T10:06:00Z")
        jobs.append(retry)
        self.assertTrue(aa.analyze_set([run])["required_ok"])
        jobs.append(dict(jobs[0], id=96, runner_name="other"))
        self.assertFalse(aa.analyze_set([run])["required_ok"])
        jobs.pop()
        jobs.pop()
        jobs[0]["conclusion"] = "success"
        jobs.append({"id": 99, "name": "optional", "status": "completed",
                     "conclusion": "skipped", "run_id": 1, "run_attempt": 1})
        self.assertEqual(exclusions(), [])
        jobs[-1].update(conclusion="cancelled", runner_id=0)
        self.assertIn("job_not_successfully_run", exclusions())
        self.assertIn("invalid_execution_timing", exclusions())
        jobs[-1].update(conclusion="success", runner_id=1, started_at=end,
                        completed_at=start)
        self.assertIn("invalid_execution_timing", exclusions())
        jobs.pop()
        run["run_attempt"] = 2
        self.assertIn("rerun", exclusions())
        run["run_attempt"] = 1
        jobs[0]["run_attempt"] = 2
        self.assertIn("job_attempt_mismatch", exclusions())
        jobs[0]["run_attempt"] = 1
        jobs[0]["created_at"] = end
        jobs[0]["started_at"] = start
        self.assertIn("invalid_queue_timing", exclusions())
        jobs[0]["created_at"] = start
        jobs[0]["steps"][0]["completed_at"] = None
        self.assertIn("invalid_step_timing", exclusions())
        jobs[0]["completed_at"] = None
        self.assertIn("invalid_execution_timing", exclusions())

    def test_partial_rerun_copies_are_counted_once(self):
        job = {"id": 1, "name": "j", "conclusion": "success", "runner_id": 3,
               "runner_name": "r", "run_attempt": 1,
               "started_at": "2026-01-05T10:00:00Z",
               "completed_at": "2026-01-05T10:05:00Z"}
        copy = dict(job, id=2, run_attempt=2)
        self.assertEqual(len(aa.unique_jobs({"jobs": [job, copy]})), 1)

    def test_superseded_revisions_of_a_fetched_branch(self):
        def run(sha, created, updated):
            return {"id": int(sha), "head_sha": sha, "event": "pull_request", "pull_request_numbers": [1],
                    "head_branch": "topic/x",
                    "created_at": f"2026-01-05T{created}:00Z",
                    "updated_at": f"2026-01-05T{updated}:00Z"}
        runs = [run("1", "10:00", "12:00"), run("2", "11:00", "11:10"),
                run("3", "13:00", "13:10")]
        sample = {f"{n}:pull_request": "branch:topic/x" for n in "123"}
        row = aa.superseded(runs, sample)[0]
        self.assertEqual((row["revisions"], row["still_live_when_replaced"]),
                         (3, 1))

    def test_superseded_workflows_on_same_revision_are_not_replacements(self):
        runs = [{"id": i, "head_sha": "abc", "event": "pull_request",
                 "head_branch": "topic/x", "created_at": f"2026-01-05T10:0{i}:00Z",
                 "updated_at": f"2026-01-05T10:1{i}:00Z"} for i in (1, 2, 3)]
        row = aa.superseded(runs, {"abc:pull_request": "branch:topic/x"})[0]
        self.assertEqual((row["revisions"], row["runs"], row["still_live_when_replaced"]), (1, 3, 0))

    def test_unnamed_matrix_leg_names_are_shortened(self):
        self.assertEqual(aa.job_name("gui-build (windows-2022, cmake -S . x)"),
                         "gui-build (windows-2022)")
        self.assertEqual(aa.job_name("Native Tests (ubuntu-24.04-arm)"),
                         "Native Tests (ubuntu-24.04-arm)")

    def test_p95_needs_twenty_values(self):
        self.assertIsNone(aa.stats([60.0] * 19)["p95_min"])
        self.assertEqual(aa.stats([60.0] * 20)["p95_min"], 1.0)
        self.assertEqual(aa.stats([])["n"], 0)

    def test_spread_picks_across_the_window(self):
        self.assertEqual(aa.spread(list(range(10)), 5), [0, 2, 4, 6, 8])
        self.assertEqual(aa.spread([1, 2], 5), [1, 2])

    def test_annotations_are_sanitized(self):
        text = aa.sanitize_message(
            "The run was canceled by @some-one. Mail a.b@example.org")
        self.assertEqual(text, "The run was canceled by <user>. Mail <email>")

    def test_fetch_keeps_only_listed_fields(self):
        raw = {"id": 1, "name": "j", "html_url": "x", "actor": "y",
               "steps": [{"name": "s", "extra": 1}]}
        job = aa.trim_job(raw)
        self.assertNotIn("actor", job)
        self.assertNotIn("html_url", job)
        self.assertNotIn("extra", job["steps"][0])

    def test_fixtures_hold_no_personal_data(self):
        for path in FIXTURES.iterdir():
            text = path.read_text()
            self.assertIsNone(re.search(r"[\w.+-]+@[\w-]+\.\w+", text))
            for key in ('"actor', '"author', '"display_title', '"head_commit'):
                self.assertNotIn(key, text)


if __name__ == "__main__":
    unittest.main()
