#!/usr/bin/env python3
"""Focused tests for the offline weighted batch campaign orchestrator (#536)."""

from __future__ import annotations

import json
import math
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import batch_orchestrator as batch

REPO_ROOT = Path(__file__).resolve().parents[2]
KUHN_MANIFEST = REPO_ROOT / "benchmarks" / "protocol" / "v1" / "examples" / "kuhn-track-a.json"


FAKE_SOLVER = """\
import argparse
import json
import os
from pathlib import Path
import sys
import time

parser = argparse.ArgumentParser()
parser.add_argument("output")
parser.add_argument("artifact")
parser.add_argument("value", type=float)
parser.add_argument("--fail-once", action="store_true")
parser.add_argument("--sleep", type=float, default=0.0)
parser.add_argument("--lock", action="store_true")
parser.add_argument("--metric", default="exploitability")
args = parser.parse_args()

marker = Path(__file__).with_name(f"fail-once-{args.value}.marker")
if args.fail_once and not marker.exists():
    marker.write_text("failed\\n", encoding="utf-8")
    print("intentional first-attempt failure", file=sys.stderr)
    raise SystemExit(3)

lock_file = None
if args.lock:
    lock_path = Path.cwd() / "active.lock"
    try:
        lock_file = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        (Path.cwd() / "overlap.marker").write_text("overlap\\n", encoding="utf-8")
        raise SystemExit(4)
if args.sleep:
    time.sleep(args.sleep)

try:
    Path(args.artifact).write_text(f"strategy value={args.value}\\n", encoding="utf-8")
    payload = {
        "quality": {
            "metric": args.metric,
            "direction": "lower_is_better",
            "estimate": args.value,
            "method": "synthetic exact fixture",
            "target": 10.0,
        }
    }
    Path(args.output).write_text(json.dumps(payload), encoding="utf-8")
finally:
    if lock_file is not None:
        os.close(lock_file)
        Path.cwd().joinpath("active.lock").unlink()
"""


FAKE_VERIFIER = """\
import argparse
import json
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("output")
parser.add_argument("artifact")
args = parser.parse_args()
Path(args.output).write_text(json.dumps({
    "status": "verified",
    "verifier": "synthetic independent verifier",
    "limitations": ["Synthetic mechanic fixture, not a poker quality certificate."],
}), encoding="utf-8")
"""


class BatchFixture:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.spec_dir = root / "specs"
        self.spec_dir.mkdir()
        self.solver = root / "fake_solver.py"
        self.verifier = root / "fake_verifier.py"
        self.solver.write_text(textwrap.dedent(FAKE_SOLVER), encoding="utf-8")
        self.verifier.write_text(textwrap.dedent(FAKE_VERIFIER), encoding="utf-8")

    def write_spec(
        self,
        name: str,
        *,
        value: float,
        seed: int,
        threads: int = 1,
        run_id: str | None = None,
        fail_once: bool = False,
        sleep: float = 0.0,
        lock: bool = False,
        metric: str = "exploitability",
    ) -> Path:
        command = [
            sys.executable,
            str(self.solver),
            "{solver_output}",
            "{strategy_artifact}",
            str(value),
        ]
        if fail_once:
            command.append("--fail-once")
        if sleep:
            command.extend(["--sleep", str(sleep)])
        if lock:
            command.append("--lock")
        if metric != "exploitability":
            command.extend(["--metric", metric])
        spec = {
            "schema": "pe-benchmark-command/v1",
            "run_id": run_id or name,
            "game_manifest": str(KUHN_MANIFEST),
            "solver": {
                "name": "synthetic-solver",
                "version": "0.1",
                "commit": "a" * 40,
                "algorithm": "synthetic",
                "parameters": {"fixture": True},
            },
            "conditions": {
                "hardware": {
                    "cpu": "test-cpu",
                    "gpu": None,
                    "memory_bytes": None,
                    "os": "test-os",
                },
                "threads": threads,
                "precision": "f64",
                "seed": seed,
                "temperature": "cold",
            },
            "command": command,
            "solver_output": "solver.json",
            "strategy_artifact": "strategy.txt",
            "verifier_command": [
                sys.executable,
                str(self.verifier),
                "{verifier_output}",
                "{strategy_artifact}",
            ],
            "verifier_output": "verifier.json",
            "stop_cause": "quality_target",
            "timeout_seconds": 30,
        }
        path = self.spec_dir / f"{name}.json"
        path.write_text(json.dumps(spec, indent=2, sort_keys=True), encoding="utf-8")
        return path

    def write_campaign(
        self,
        name: str = "campaign.json",
        *,
        jobs: list[dict],
        workers: int = 1,
        max_total_threads: int | None = None,
        max_attempts: int = 1,
        weighting: str | None = None,
    ) -> Path:
        document = {
            "schema": "pe-solver-batch-campaign/v1",
            "campaign_id": "synthetic-batch-v1",
            "workers": workers,
            "max_attempts": max_attempts,
            "jobs": jobs,
        }
        if max_total_threads is not None:
            document["max_total_threads"] = max_total_threads
        if weighting is not None:
            document["weighting"] = weighting
        path = self.root / name
        path.write_text(json.dumps(document, indent=2, sort_keys=True), encoding="utf-8")
        return path


class CampaignValidationTests(unittest.TestCase):
    def river_fixture(self, root, binary=None):
        fixture = BatchFixture(root)
        manifest = json.loads(KUHN_MANIFEST.read_text())
        manifest["game_id"] = "synthetic_plo4_river"
        manifest["rules"]["variant"] = "plo4"
        manifest["state"].update(street="river", board=list(("Ks", "9d", "4c", "2h", "Ts")), pot=10)
        manifest["players"] = [{"position": "P0", "stack": 100}, {"position": "P1", "stack": 100}]
        manifest["ranges"] = [[{"hand": "AsAhKdQd", "weight": 1}], [{"hand": "2s2d3h3c", "weight": 1}]]
        manifest_path = root / "game.json"
        options = ["--board", "Ks9d4c2hTs", "--pot", "10", "--stack", "100",
                   "--first-to-act", "0", "--big-blind", "2", "--bet-fractions", "0.5",
                   "--raise-fractions", "none", "--range0", "AsAhKdQd", "--range1", "2s2d3h3c",
                   "--precision", "f64", "--iterations", "1", "--exploitability-interval", "1",
                   "--seed", "1"]
        if binary:
            binary = str(Path(binary).resolve())
            data = subprocess.check_output([binary, *options, "--preflight-only", "--preflight-profile"])
            subprocess.run([binary, *options, "--tree-manifest", str(root / "tree.json")],
                           stdout=subprocess.DEVNULL, check=True)
            binary_sha = hashlib.sha256(Path(binary).read_bytes()).hexdigest()
        else:
            binary = str((root / "pe-plo4-lane-a").resolve())
            binary_sha = "a" * 64
            data = json.dumps({"schema": "pe-plo4-lane-a-preflight/v1", "model": "plo4",
                "street": "river", "verdict": "fits", "device_peak_bytes": 0, "profile_bytes": 10,
                "tree_hash": "sha256:" + "c" * 64,
                "estimate_hash": "sha256:" + "b" * 64, "host_peak_bytes": 100}).encode()
            (root / "tree.json").write_text(json.dumps({
                "schema": "pe-plo4-river-tree/v1", "tree_hash": "sha256:" + "c" * 64}))
        report = json.loads(data)
        manifest["action_tree"] = {"format": "pe-plo4-river-tree/v1",
            "artifact": str(root / "tree.json"),
            "sha256": hashlib.sha256((root / "tree.json").read_bytes()).hexdigest()}
        manifest_path.write_text(json.dumps(manifest))
        (root / "river.json").write_bytes(data)
        config = {"binary": binary, "binary_sha256": binary_sha, "options": options,
                  "estimate_hash": report["estimate_hash"], "host_bytes": report["host_peak_bytes"],
                  "report_sha256": hashlib.sha256(data).hexdigest(), "target_mbb": 10,
                  "game_sha256": batch.canonical_hash(manifest)}
        jobs = []
        for name in ("a", "b"):
            spec_path = fixture.write_spec(name, value=1, seed=1)
            spec = json.loads(spec_path.read_text())
            spec["game_manifest"] = str(manifest_path)
            spec["stop_cause"] = "max_iterations"
            spec["solver"]["name"] = "pe-plo4-lane-a"
            spec["solver"]["algorithm"] = "dcfr"
            spec["solver"]["parameters"]["river_job"] = config
            spec["command"] = batch.river_batch_job.command_for(config)
            # Distinct output identities for the admission test.
            spec["solver"]["parameters"]["case"] = name
            spec_path.write_text(json.dumps(spec))
            jobs.append({"label": name, "command_spec": f"specs/{name}.json", "weight": 1,
                         "job_id": batch.compute_job_id(spec, config["game_sha256"]),
                         "river_preflight": {"report": "river.json", "sha256": config["report_sha256"]}})
        path = fixture.write_campaign(jobs=jobs, workers=2, max_total_threads=2)
        document = json.loads(path.read_text())
        document["max_total_host_bytes"] = config["host_bytes"]
        path.write_text(json.dumps(document))
        return path, document, config, report

    def test_pinned_river_preflight_controls_host_admission(self) -> None:
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            path, document, config, report = self.river_fixture(root)
            with patch.object(batch.river_batch_job, "preflight", return_value=report):
                campaign = batch.load_campaign(path)
                with patch.object(batch, "_execute_job", return_value={"status": "failed"}):
                    _, _, peak = batch._run_scheduled_jobs(campaign, list(campaign.jobs), root, batch.RUN_SCRIPT)
                self.assertEqual(peak, 100)
                document["max_total_host_bytes"] = 200
                path.write_text(json.dumps(document))
                campaign = batch.load_campaign(path)
                with patch.object(batch, "_execute_job", return_value={"status": "failed"}):
                    _, _, peak = batch._run_scheduled_jobs(campaign, list(campaign.jobs), root, batch.RUN_SCRIPT)
                self.assertEqual(peak, 200)
                document["max_total_host_bytes"] = 99
                path.write_text(json.dumps(document))
                with self.assertRaisesRegex(batch.CampaignError, "exceeds max_total_host_bytes"):
                    batch.load_campaign(path)
                document["max_total_host_bytes"] = 200
                path.write_text(json.dumps(document))
                (root / "river.json").write_text("{}")
                with self.assertRaisesRegex(batch.CampaignError, "digest mismatch"):
                    batch.load_campaign(path)

    def test_queued_attempt_uses_validated_spec_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            fixture = BatchFixture(root)
            spec_path = fixture.write_spec("a", value=1, seed=7)
            path = fixture.write_campaign(jobs=[
                {"label": "a", "command_spec": "specs/a.json", "weight": 1}
            ])
            campaign = batch.load_campaign(path)
            spec_path.write_text('{"command": ["missing"]}')
            result = batch._run_attempt(campaign, campaign.jobs[0], root / "out", 1, batch.RUN_SCRIPT)
            self.assertEqual(result["status"], "completed", result)
            self.assertEqual(result["report"]["solver"], campaign.jobs[0].spec["solver"])

    def test_river_options_reject_duplicate_cards_and_hands(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            _, _, config, _ = self.river_fixture(Path(raw))
            for option, value in (("--range0", "KsAsKdQd"),
                                  ("--board", "KsKs4c2hTs"),
                                  ("--range0", "AsAsKdQd"),
                                  ("--range0", "AsAhKdQd,AhAsQdKd"),
                                  ("--range0", "AsAhKdQd:0")):
                with self.subTest(option=option, value=value):
                    changed = dict(config)
                    changed["options"] = list(config["options"])
                    index = changed["options"].index(option)
                    changed["options"][index + 1] = value
                    with self.assertRaises(ValueError):
                        batch.river_batch_job.validate(changed)

    def test_river_admission_rejects_unbound_command_and_schema(self) -> None:
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            path, document, _, report = self.river_fixture(root)
            spec_path = root / "specs/a.json"
            spec = json.loads(spec_path.read_text())
            spec["command"] = ["python", "kuhn.py"]
            spec_path.write_text(json.dumps(spec))
            document["jobs"][0].pop("job_id")
            path.write_text(json.dumps(document))
            with self.assertRaisesRegex(batch.CampaignError, "invalid campaign manifest"):
                batch.load_campaign(path)
            document["jobs"][0]["job_id"] = batch.compute_job_id(
                spec, batch.canonical_hash(json.loads((root / "game.json").read_text())))
            path.write_text(json.dumps(document))
            with patch.object(batch.river_batch_job, "preflight", return_value=report):
                with self.assertRaisesRegex(batch.CampaignError, "incompatible river preflight"):
                    batch.load_campaign(path)
            document.pop("max_total_host_bytes")
            path.write_text(json.dumps(document))
            with self.assertRaisesRegex(batch.CampaignError, "invalid campaign manifest"):
                batch.load_campaign(path)

    @unittest.skipUnless(os.environ.get("PE_PLO4_LANE_A"), "native lane A not provided")
    def test_native_river_adapter(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            path, _, config, _ = self.river_fixture(root, os.environ["PE_PLO4_LANE_A"])
            self.assertEqual(batch.load_campaign(path).jobs[0].host_reservation_bytes, config["host_bytes"])
            strategy, output = root / "strategy.json", root / "output.json"
            import base64
            encoded = base64.urlsafe_b64encode(json.dumps(config).encode()).decode()
            subprocess.run([sys.executable, str(Path(batch.river_batch_job.__file__)), "--config", encoded,
                            "--output", str(output), "--strategy", str(strategy)], check=True)
            self.assertTrue(strategy.is_file())
            self.assertIn("quality", json.loads(output.read_text()))
            result = batch.run_campaign(path, root / "campaign-output")
            self.assertTrue(all(j["status"] == "completed" for j in result["jobs"]), result["jobs"])

    def test_hash_pinned_kuhn_fixture_uses_lf_line_endings(self) -> None:
        artifact = REPO_ROOT / "research" / "fixtures" / "kuhn_poker_v1.json"
        for path in (KUHN_MANIFEST, artifact):
            self.assertNotIn(
                b"\r\n",
                path.read_bytes(),
                f"{path} must keep LF line endings on every platform",
            )

    def test_job_id_is_deterministic_and_ignores_run_id(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            fixture = BatchFixture(Path(raw))
            spec_path = fixture.write_spec("a", value=1.0, seed=7)
            spec = json.loads(spec_path.read_text(encoding="utf-8"))
            game_sha = batch.canonical_hash(json.loads(KUHN_MANIFEST.read_text(encoding="utf-8")))
            first = batch.compute_job_id(spec, game_sha)
            changed_run = dict(spec)
            changed_run["run_id"] = "another-run-id"
            self.assertEqual(first, batch.compute_job_id(changed_run, game_sha))
            changed_seed = json.loads(json.dumps(spec))
            changed_seed["conditions"]["seed"] += 1
            self.assertNotEqual(first, batch.compute_job_id(changed_seed, game_sha))

    def test_duplicate_configuration_is_rejected_even_with_distinct_run_ids(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            fixture = BatchFixture(Path(raw))
            fixture.write_spec("a", value=1.0, seed=7, run_id="run-a")
            fixture.write_spec("b", value=1.0, seed=7, run_id="run-b")
            campaign_path = fixture.write_campaign(jobs=[
                {"label": "board-a", "command_spec": "specs/a.json", "weight": 1},
                {"label": "board-b", "command_spec": "specs/b.json", "weight": 2},
            ])
            with self.assertRaisesRegex(batch.CampaignError, "duplicate job configuration"):
                batch.load_campaign(campaign_path)

    def test_invalid_weight_and_unknown_weighting_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            fixture = BatchFixture(Path(raw))
            fixture.write_spec("a", value=1.0, seed=7)
            campaign_path = fixture.write_campaign(jobs=[
                {"label": "board-a", "command_spec": "specs/a.json", "weight": 0},
            ])
            with self.assertRaisesRegex(batch.CampaignError, "weight"):
                batch.load_campaign(campaign_path)
            campaign_path = fixture.write_campaign(
                name="symmetry.json",
                jobs=[{"label": "board-a", "command_spec": "specs/a.json", "weight": 1}],
                weighting="suit_isomorphism",
            )
            with self.assertRaisesRegex(batch.CampaignError, "invalid campaign manifest"):
                batch.load_campaign(campaign_path)

    def test_thread_budget_below_a_job_budget_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            fixture = BatchFixture(Path(raw))
            fixture.write_spec("a", value=1.0, seed=7, threads=2)
            campaign_path = fixture.write_campaign(
                jobs=[{"label": "board-a", "command_spec": "specs/a.json", "weight": 1}],
                max_total_threads=1,
            )
            with self.assertRaisesRegex(batch.CampaignError, "max_total_threads"):
                batch.load_campaign(campaign_path)


class CampaignExecutionTests(unittest.TestCase):
    def test_host_admission_backfills_oldest_fitting_job(self) -> None:
        from threading import Event, Lock
        from types import SimpleNamespace
        from unittest.mock import patch

        for constraint in ("host", "threads"):
            with self.subTest(constraint=constraint):
                # A and B cannot overlap, while A and C can. A waits for C
                # so the test observes actual concurrent backfilling.
                jobs = [SimpleNamespace(job_id=name, threads=threads, host_reservation_bytes=host)
                        for name, threads, host in (
                            ("a", 2, 60), ("b", 2 if constraint == "threads" else 1, 80), ("c", 1, 40))]
                campaign = SimpleNamespace(workers=2, max_total_threads=3,
                                           max_total_host_bytes=100 if constraint == "host" else 1000)
                started, release = Event(), Event()
                lock, active, overlap = Lock(), set(), []

                def execute(_campaign, job, *_args):
                    with lock:
                        active.add(job.job_id)
                        overlap.append(set(active))
                    try:
                        if job.job_id == "a":
                            started.set()
                            if not release.wait(5):
                                raise AssertionError("fitting job was not backfilled")
                        if job.job_id == "c":
                            if not started.wait(5):
                                raise AssertionError("first job did not start")
                            release.set()
                        return {"status": "completed"}
                    finally:
                        with lock:
                            active.remove(job.job_id)

                with patch.object(batch, "_execute_job", side_effect=execute):
                    results, peak_threads, peak_host = batch._run_scheduled_jobs(
                        campaign, jobs, Path("unused"), batch.RUN_SCRIPT)
                self.assertEqual(set(results), {"a", "b", "c"})
                self.assertTrue(any({"a", "c"} <= group for group in overlap))
                self.assertFalse(any({"a", "b"} <= group for group in overlap))
                self.assertLessEqual(peak_threads, campaign.max_total_threads)
                self.assertLessEqual(peak_host, campaign.max_total_host_bytes)

    def test_weighted_batch_agrees_with_independent_enumeration(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            fixture = BatchFixture(root)
            rows = [("board-a", 0.5, 1.0), ("board-b", 1.0, 2.0), ("board-c", 2.0, 3.0)]
            for index, (label, value, weight) in enumerate(rows):
                fixture.write_spec(label, value=value, seed=10 + index)
            campaign_path = fixture.write_campaign(
                jobs=[
                    {"label": label, "command_spec": f"specs/{label}.json", "weight": weight}
                    for label, _, weight in rows
                ],
                workers=2,
                max_total_threads=2,
            )
            report = batch.run_campaign(campaign_path, root / "out")
            summary = report["summary"]
            self.assertEqual(summary["completed_jobs"], 3)
            self.assertEqual(summary["failed_jobs"], 0)
            self.assertAlmostEqual(summary["coverage"], 1.0)
            expected_mean = sum(value * weight for _, value, weight in rows) / sum(
                weight for _, _, weight in rows
            )
            expected_worst = max(value for _, value, _ in rows)
            self.assertAlmostEqual(
                summary["aggregate"]["weighted_quality_mean"], expected_mean, places=12
            )
            self.assertAlmostEqual(summary["aggregate"]["worst_quality"], expected_worst)
            self.assertEqual(summary["aggregate"]["completed_weight"], 6.0)
            self.assertTrue(summary["all_targets_reached"])
            self.assertIsNotNone(summary["quality_certificate"])
            self.assertEqual(summary["quality_certificate"]["job_count"], 3)
            for entry in report["jobs"]:
                self.assertEqual(entry["status"], "completed")
                self.assertFalse(entry["reused"])
                self.assertTrue(entry["target_reached"])
                self.assertEqual(entry["report"]["verification"]["status"], "verified")
                self.assertTrue(math.isfinite(entry["report"]["quality"]["estimate"]))

    def test_serial_and_parallel_runs_have_equal_semantic_results(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            fixture = BatchFixture(root)
            rows = [("a", 0.25, 1), ("b", 1.5, 2), ("c", 3.0, 4)]
            for index, (name, value, _) in enumerate(rows):
                fixture.write_spec(name, value=value, seed=20 + index)
            jobs = [
                {"label": name, "command_spec": f"specs/{name}.json", "weight": weight}
                for name, _, weight in rows
            ]
            serial_manifest = fixture.write_campaign(
                "serial.json", jobs=jobs, workers=1, max_total_threads=1
            )
            parallel_manifest = fixture.write_campaign(
                "parallel.json", jobs=jobs, workers=3, max_total_threads=3
            )
            serial = batch.run_campaign(serial_manifest, root / "serial-out")
            parallel = batch.run_campaign(parallel_manifest, root / "parallel-out")
            self.assertEqual(serial["peak_external_threads"], 1)
            self.assertLessEqual(parallel["peak_external_threads"], 3)
            self.assertAlmostEqual(
                serial["summary"]["aggregate"]["weighted_quality_mean"],
                parallel["summary"]["aggregate"]["weighted_quality_mean"],
                places=12,
            )
            self.assertAlmostEqual(
                serial["summary"]["aggregate"]["worst_quality"],
                parallel["summary"]["aggregate"]["worst_quality"],
                places=12,
            )
            serial_jobs = {
                entry["label"]: (entry["job_id"], entry["report"]["quality"],
                                 entry["report"]["strategy_artifact_sha256"])
                for entry in serial["jobs"]
            }
            parallel_jobs = {
                entry["label"]: (entry["job_id"], entry["report"]["quality"],
                                 entry["report"]["strategy_artifact_sha256"])
                for entry in parallel["jobs"]
            }
            self.assertEqual(serial_jobs, parallel_jobs)

    def test_thread_admission_serializes_jobs_when_budget_is_one_thread(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            fixture = BatchFixture(root)
            fixture.write_spec("a", value=1.0, seed=1, sleep=0.15, lock=True)
            fixture.write_spec("b", value=2.0, seed=2, sleep=0.15, lock=True)
            campaign_path = fixture.write_campaign(
                jobs=[
                    {"label": "a", "command_spec": "specs/a.json", "weight": 1},
                    {"label": "b", "command_spec": "specs/b.json", "weight": 1},
                ],
                workers=2,
                max_total_threads=1,
            )
            report = batch.run_campaign(campaign_path, root / "out")
            self.assertEqual(report["summary"]["completed_jobs"], 2)
            self.assertEqual(report["peak_external_threads"], 1)
            self.assertFalse((fixture.spec_dir / "overlap.marker").exists())

    def test_retry_and_resume_reuse_immutable_result_without_new_attempt(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            fixture = BatchFixture(root)
            fixture.write_spec("a", value=1.5, seed=3, fail_once=True)
            campaign_path = fixture.write_campaign(
                jobs=[{"label": "a", "command_spec": "specs/a.json", "weight": 1}],
                workers=1,
                max_attempts=2,
            )
            output_dir = root / "out"
            first = batch.run_campaign(campaign_path, output_dir)
            self.assertEqual(first["summary"]["completed_jobs"], 1)
            entry = first["jobs"][0]
            self.assertEqual([item["status"] for item in entry["attempts"]],
                             ["failed", "completed"])
            attempt_root = output_dir / "attempts" / entry["job_id"]
            self.assertEqual(sorted(path.name for path in attempt_root.iterdir()),
                             ["attempt-001", "attempt-002"])
            result_path = output_dir / "results" / f"{entry['job_id']}.json"
            result_hash = hashlib.sha256(result_path.read_bytes()).hexdigest()

            second = batch.run_campaign(campaign_path, output_dir)
            self.assertEqual(second["summary"]["completed_jobs"], 1)
            self.assertEqual(second["summary"]["completed_weight"], 1.0)
            self.assertTrue(second["jobs"][0]["reused"])
            self.assertEqual([item["status"] for item in second["jobs"][0]["attempts"]],
                             ["failed", "completed"])
            self.assertEqual(sorted(path.name for path in attempt_root.iterdir()),
                             ["attempt-001", "attempt-002"])
            self.assertEqual(
                hashlib.sha256(result_path.read_bytes()).hexdigest(), result_hash
            )

    def test_partial_attempt_directory_is_preserved_on_resume(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            fixture = BatchFixture(root)
            fixture.write_spec("a", value=1.0, seed=4)
            campaign_path = fixture.write_campaign(
                jobs=[{"label": "a", "command_spec": "specs/a.json", "weight": 1}],
                workers=1,
            )
            campaign = batch.load_campaign(campaign_path)
            job_id = campaign.jobs[0].job_id
            output_dir = root / "out"
            partial_dir = output_dir / "attempts" / job_id / "attempt-001"
            partial_dir.mkdir(parents=True)
            partial_file = partial_dir / "partial.txt"
            partial_file.write_text("interrupted attempt\n", encoding="utf-8")

            report = batch.run_campaign(campaign_path, output_dir)
            self.assertEqual(report["summary"]["completed_jobs"], 1)
            self.assertEqual(partial_file.read_text(encoding="utf-8"),
                             "interrupted attempt\n")
            attempt_root = output_dir / "attempts" / job_id
            self.assertEqual(sorted(path.name for path in attempt_root.iterdir()),
                             ["attempt-001", "attempt-002"])
            self.assertEqual(report["jobs"][0]["attempts"][0]["attempt"], 2)

    def test_failed_job_prevents_aggregate_quality_certificate(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            fixture = BatchFixture(root)
            fixture.write_spec("good", value=1.0, seed=5)
            fixture.write_spec("bad", value=2.0, seed=6, fail_once=True)
            campaign_path = fixture.write_campaign(
                jobs=[
                    {"label": "good", "command_spec": "specs/good.json", "weight": 1},
                    {"label": "bad", "command_spec": "specs/bad.json", "weight": 3},
                ],
                workers=1,
                max_attempts=1,
            )
            report = batch.run_campaign(campaign_path, root / "out")
            summary = report["summary"]
            self.assertEqual(summary["completed_jobs"], 1)
            self.assertEqual(summary["failed_jobs"], 1)
            self.assertAlmostEqual(summary["coverage"], 0.25)
            self.assertIsNone(summary["quality_certificate"])
            self.assertEqual(summary["aggregate"]["status"], "partial")
            self.assertEqual(summary["failed_job_ids"],
                             [entry["job_id"] for entry in report["jobs"]
                              if entry["status"] == "failed"])
            failed_entry = next(entry for entry in report["jobs"]
                                if entry["status"] == "failed")
            self.assertIn("error", failed_entry)

    def test_mismatched_quality_definitions_prevent_aggregation(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            fixture = BatchFixture(root)
            fixture.write_spec("a", value=1.0, seed=7)
            fixture.write_spec("b", value=2.0, seed=8, metric="another-metric")
            campaign_path = fixture.write_campaign(
                jobs=[
                    {"label": "a", "command_spec": "specs/a.json", "weight": 1},
                    {"label": "b", "command_spec": "specs/b.json", "weight": 1},
                ],
                workers=2,
                max_total_threads=2,
            )
            report = batch.run_campaign(campaign_path, root / "out")
            summary = report["summary"]
            self.assertEqual(summary["completed_jobs"], 2)
            self.assertIsNone(summary["aggregate"])
            self.assertIsNone(summary["quality_certificate"])
            self.assertIn("quality definitions differ across completed jobs",
                          summary["unsupported"])


if __name__ == "__main__":
    unittest.main()
