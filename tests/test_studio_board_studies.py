"""Offline Studio batch checks. Set PE_STUDIO_TEST_BIN to run native integration."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import studio_board_studies as study
import studio_plo4_adapter as native


class StudyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.plan = self.root / "plan.json"
        self.document = native.read(ROOT / "tools/examples/studio-board-plan.json")
        self.save_plan()
        self.bins = self.root / "bin"
        self.bins.mkdir()
        for name in ("pe-plo4-lane-a", "pe-plo4-certify"):
            (self.bins / native.binary_name(name)).write_text("fixture")

    def save_plan(self):
        native.write(self.plan, self.document)

    def test_preview_validation_and_exclusions(self):
        with patch.object(native, "preflight", return_value={"host_peak_bytes": 100, "estimate_hash": "x"}):
            preview = study.preview(self.plan, self.bins, 1000)
            self.assertEqual(preview["estimated_peak_bytes"], 100)
            self.assertEqual(preview["excluded"][0]["board"], "As7c5d3h2s")
            with self.assertRaises(ValueError):
                study.preview(self.plan, self.bins, 99)
        self.document["boards"][0]["ranges"][0].append(
            copy.deepcopy(self.document["boards"][0]["ranges"][0][0]))
        self.save_plan()
        with self.assertRaises(ValueError):
            study.preview(self.plan, self.bins, 1000)

    def test_output_isolation(self):
        dest = self.root / "study"
        study.prepare_root(dest, "identity", False)
        with self.assertRaises(ValueError):
            study.prepare_root(dest, "other", True)
        with self.assertRaises(ValueError):
            study.prepare_root(dest, "identity", False)
        link = self.root / "link"
        link.symlink_to(dest, target_is_directory=True)
        with self.assertRaises(ValueError):
            study.prepare_root(link, "identity", True)
        (dest / "unsafe").symlink_to(self.plan)
        with self.assertRaises(ValueError):
            study.prepare_root(dest, "identity", True)

    def test_exclusive_publication_is_atomic(self):
        path = self.root / "result.json"
        with patch.object(study.batch.os, "link", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                study.batch._write_exclusive(path, {"ok": True})
        self.assertFalse(path.exists())
        study.batch._write_exclusive(path, {"ok": True})
        with self.assertRaises(study.batch.CampaignError):
            study.batch._write_exclusive(path, {"ok": False})
        self.assertEqual(native.read(path), {"ok": True})

    @unittest.skipUnless(os.name == "posix", "uses a shell script fixture")
    def test_cancelled_preflight_stops(self):
        lane = self.bins / "pe-plo4-lane-a"
        lane.write_text("#!" + sys.executable + "\nimport time\ntime.sleep(30)\n")
        lane.chmod(0o755)
        with patch.object(native, "lane_args", return_value=[str(lane)]):
            with self.assertRaises(InterruptedError):
                native.preflight({}, 1000, lambda: True)

    @unittest.skipUnless(os.name == "posix", "requires process groups")
    def test_stop_after_worker_exit(self):
        marker = self.root / "survived"
        code = ("import subprocess,sys; subprocess.Popen([sys.executable,'-c',"
                + repr("import time; from pathlib import Path; time.sleep(2); Path(" + repr(str(marker)) + ").touch()") + "])" )
        process = subprocess.Popen([sys.executable, "-c", code], start_new_session=True)
        process.wait(timeout=5)
        study.stop_tree(process)
        study.stop_tree(process)
        time.sleep(2.1)
        self.assertFalse(marker.exists())

    def test_windows_worker_gate_and_assignment_failure(self):
        job, process = MagicMock(), MagicMock()
        process.pid = 123
        process.poll.return_value = None
        module = MagicMock()
        module.WindowsJob.return_value = job
        with patch.dict(sys.modules, {"studio_windows_job": module}), \
             patch.object(study.os, "name", "nt"), \
             patch.object(study.subprocess, "Popen", return_value=process) as launch:
            worker = study.start_worker(["python", "study.py", "_worker", "campaign", "root"])
            launch.assert_called_once_with(
                ["python", "study.py", "_worker_wait", "campaign", "root"], stdin=subprocess.PIPE)
            job.assign.assert_called_once_with(123)
            process.stdin.write.assert_called_once_with(b"1")
            study.stop_tree(worker)
            study.stop_tree(worker)
            job.close.assert_called_once()
            job.reset_mock()
            process.reset_mock()
            job.assign.side_effect = OSError("assignment refused")
            with self.assertRaises(OSError):
                study.start_worker(["python", "study.py", "_worker", "campaign", "root"])
            process.stdin.write.assert_not_called()
            process.kill.assert_called_once()
            job.close.assert_called_once()

    @unittest.skipUnless(os.name == "nt", "requires Windows job objects")
    def test_windows_job_stops_descendants_only(self):
        from studio_windows_job import WindowsJob
        marker = self.root / "survived"
        ready = self.root / "ready"
        child = ("import time; from pathlib import Path; time.sleep(3); "
                 "Path(" + repr(str(marker)) + ").touch()")
        code = ("import subprocess,sys,time; from pathlib import Path; "
                "sys.stdin.buffer.read(1); subprocess.Popen([sys.executable,'-c'," + repr(child) + "]); "
                "Path(" + repr(str(ready)) + ").touch(); time.sleep(30)")
        job = WindowsJob()
        process = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE)
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            job.assign(process.pid)
            process.stdin.write(b"1")
            process.stdin.close()
            deadline = time.monotonic() + 10
            while not ready.exists() and time.monotonic() < deadline:
                time.sleep(.05)
            self.assertTrue(ready.exists())
            job.close()
            process.wait(timeout=10)
            time.sleep(3.2)
            self.assertFalse(marker.exists())
            self.assertIsNone(other.poll())
        finally:
            job.close()
            if process.poll() is None:
                process.kill()
            process.wait()
            other.terminate()
            other.wait()

    @unittest.skipUnless(os.environ.get("PE_STUDIO_TEST_BIN") and os.name == "posix",
                         "requires native PLO4 binaries and POSIX")
    def test_native_retry_cancel_resume(self):
        real = Path(os.environ["PE_STUDIO_TEST_BIN"]).resolve()
        lane = self.bins / "pe-plo4-lane-a"
        lane.write_text(
            "#!" + sys.executable + "\n"
            "import os, sys, time\nfrom pathlib import Path\n"
            "args=sys.argv[1:]\n"
            "if '--preflight-only' not in args:\n"
            " seed=args[args.index('--seed')+1]\n"
            " marker=Path(" + repr(str(self.root)) + ") / ('seed-'+seed)\n"
            " if seed == '22' and not marker.exists():\n"
            "  marker.touch(); sys.exit(3)\n"
            " if seed == '33' and not marker.exists():\n"
            "  marker.touch(); time.sleep(30)\n"
            "os.execv(" + repr(str(real / lane.name)) + ", [" + repr(str(real / lane.name)) + ", *args])\n")
        lane.chmod(0o755)
        cert = self.bins / "pe-plo4-certify"
        cert.write_text("#!" + sys.executable + "\nimport os,sys\n"
                        "os.execv(" + repr(str(real / cert.name)) + ", [" +
                        repr(str(real / cert.name)) + ", *sys.argv[1:]])\n")
        cert.chmod(0o755)
        first = self.document["boards"][0]
        self.document["boards"] = [dict(copy.deepcopy(first), seed=n) for n in (11, 22, 33)]
        self.save_plan()
        preview = study.preview(self.plan, self.bins, 1024**3)
        cancel = threading.Event()
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(other.wait)
        self.addCleanup(other.terminate)
        dest = self.root / "run"

        def update(_):
            if (self.root / "seed-33").exists():
                cancel.set()

        partial = study.run_study(self.plan, self.bins, preview, dest, False, cancel.is_set, update)
        self.assertEqual(partial["counts"]["complete"] + partial["counts"]["censored"], 2)
        self.assertEqual(partial["counts"]["interrupted"], 1)
        self.assertIsNone(other.poll())
        final = study.run_study(self.plan, self.bins, preview, dest, True, lambda: False, lambda _: None)
        self.assertEqual(final["counts"]["complete"] + final["counts"]["censored"], 3)
        self.assertEqual(len({j["job_id"] for j in final["jobs"]}), 3)
        self.assertEqual([j["attempts"] for j in final["jobs"]], [1, 2, 2])
        report = native.read(dest / "batch-report.json")
        reference_dir = self.root / "reference"
        reference_path = self.root / "reference.json"
        subprocess.run([sys.executable, str(ROOT / "benchmarks/solver/batch_orchestrator.py"),
                        "run", str(dest / "inputs/campaign.json"), "--output-dir", str(reference_dir),
                        "--output", str(reference_path)], check=True)
        reference = native.read(reference_path)
        self.assertEqual(report["summary"], reference["summary"])
        self.assertEqual(report["campaign_manifest_sha256"], reference["campaign_manifest_sha256"])
        self.assertEqual([j["job_id"] for j in report["jobs"]], [j["job_id"] for j in reference["jobs"]])
        self.assertEqual(len(list((dest / "results").glob("*.json"))), 3)
        self.assertIsNone(other.poll())


if __name__ == "__main__":
    unittest.main()
