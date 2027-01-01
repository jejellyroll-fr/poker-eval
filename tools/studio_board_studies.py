#!/usr/bin/env python3
"""Local Studio front end for the existing solver batch orchestrator."""
import os
import shutil
from pathlib import Path
import signal
import subprocess  # nosec B404
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks" / "solver"))
import batch_orchestrator as batch
import studio_plo4_adapter as native


def preview(plan, binaries, budget, cancelled=lambda: False):
    if type(budget) is not int or budget <= 0:
        raise ValueError("memory budget must be positive")
    plan = Path(plan).resolve(strict=True)
    binaries = Path(binaries).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="studio-preview-") as directory:
        campaign = batch.load_campaign(native.prepare(plan, Path(directory).resolve(), binaries, budget))
        rows = []
        for job in campaign.jobs:
            if cancelled():
                raise InterruptedError("Preview cancelled")
            config = native.read(job.game_manifest["action_tree"]["artifact"])
            report = native.preflight(config, budget, cancelled)
            rows.append({"label": job.label, "board": config["board"],
                         "ranges": config["ranges"], "target_percent": config["target_percent"],
                         "threads": job.threads, "estimated_bytes": report["host_peak_bytes"],
                         "estimate_hash": report["estimate_hash"]})
    peak = max(row["estimated_bytes"] for row in rows)
    if peak > budget:
        raise ValueError("estimated memory exceeds budget")
    identity = batch.canonical_hash({"plan": native.digest(plan), "binaries": str(binaries),
        "lane": native.digest(binaries / native.binary_name("pe-plo4-lane-a")),
        "certify": native.digest(binaries / native.binary_name("pe-plo4-certify")), "budget": budget})
    return {"schema": "pe-studio-batch-preview/v1", "identity": identity, "jobs": rows,
            "excluded": [{"index": i, "board": b["board"]}
                         for i, b in enumerate(native.read(plan)["boards"]) if not b.get("enabled", True)],
            "workers": 1, "max_total_threads": 1, "estimated_peak_bytes": peak,
            "memory_budget_bytes": budget}


def prepare_root(root, identity, resume):
    root = Path(root).absolute()
    if root != root.resolve():
        raise ValueError("output root must not contain symlinks or parent traversal")
    marker = root / "studio-study.json"
    if resume:
        if not marker.is_file() or native.read(marker).get("identity") != identity:
            raise ValueError("resume requires a compatible Studio study")
        if any(p.is_symlink() for p in root.rglob("*")):
            raise ValueError("study contains a symlink")
    else:
        if root.exists() and any(root.iterdir()):
            raise ValueError("choose a fresh empty output directory")
        root.mkdir(parents=True, exist_ok=True)
        batch._write_exclusive(marker, {"schema": "pe-studio-study/v1", "identity": identity})
    return root


def status(campaign, root, active):
    rows = []
    report_path = root / "batch-report.json"
    terminal = {j["job_id"]: j["status"] for j in native.read(report_path)["jobs"]} if report_path.exists() and not active else {}
    progress_path = root / ".studio-progress.json"
    progress = {}
    if active and progress_path.exists():
        document = native.read(progress_path)
        if document["campaign_id"] != campaign.campaign_id:
            raise ValueError("worker progress belongs to a different campaign")
        progress = document["jobs"]
    for job in campaign.jobs:
        try:
            stored = batch._load_existing_result(campaign, job, root)
        except batch.CampaignError:
            # The orchestrator creates immutable results exclusively. A reader
            # can briefly observe the file before its write has completed.
            if not active:
                raise
            stored = None
        attempts = root / "attempts" / job.job_id
        dirs = list(attempts.glob("attempt-*")) if attempts.exists() else []
        if stored:
            state = "complete" if batch._target_reached(stored["report"]["quality"]) else "censored"
        elif active:
            # Old attempts may belong to a previous, interrupted invocation.
            # Only the current scheduler can identify the running job.
            state = {"running": "running", "failed": "failed"}.get(progress.get(job.job_id), "queued")
        elif not dirs:
            state = "queued"
        else:
            state = "failed" if terminal.get(job.job_id) == "failed" else "interrupted"
        rows.append({"job_id": job.job_id, "label": job.label, "state": state, "attempts": len(dirs)})
    return {"schema": "pe-studio-batch-status/v1", "jobs": rows,
            "counts": {s: sum(r["state"] == s for r in rows)
                       for s in ("queued", "running", "complete", "censored", "interrupted", "failed")}}


def stop_tree(process):
    """Stop the worker's dedicated session, even if its leader already exited."""
    if isinstance(process, WindowsWorker):
        process.close()
        return
    if getattr(process, "_studio_group_stopped", False):
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    finally:
        process.wait()
    # A second signal can target a reused process-group ID after the first stop.
    process._studio_group_stopped = True


class WindowsWorker:
    """Own a Windows job handle until all worker descendants have stopped."""
    def __init__(self, process, job):
        self.process, self.job = process, job

    @property
    def returncode(self):
        return self.process.returncode

    def poll(self):
        return self.process.poll()

    def close(self):
        if self.job is not None:
            self.job.close()
            self.job = None
        self.process.wait()


def start_worker(command):
    if os.name == "posix":
        # nosemgrep
        return subprocess.Popen(command, start_new_session=True)  # nosec B603
    if os.name != "nt":
        raise ValueError("unsupported worker process platform")
    from studio_windows_job import WindowsJob
    job = WindowsJob()
    process = None
    try:
        # The worker waits for the gate before it can launch any descendants.
        gated = [command[0], command[1], "_worker_wait", *command[3:]]
        # nosemgrep
        process = subprocess.Popen(gated, stdin=subprocess.PIPE)  # nosec B603
        job.assign(process.pid)
        process.stdin.write(b"1")
        process.stdin.close()
        return WindowsWorker(process, job)
    except BaseException:
        job.close()
        if process is not None:
            if process.poll() is None:
                process.kill()
            process.wait()
        raise


def run_study(plan, binaries, data, root, resume, cancelled, update):
    if os.name not in ("posix", "nt"):
        raise ValueError("unsupported worker process platform")
    if preview(plan, binaries, data["memory_budget_bytes"], cancelled)["identity"] != data["identity"]:
        raise ValueError("inputs changed after preview")
    root = prepare_root(root, data["identity"], resume)
    lock = root / ".studio-running"
    with lock.open("x") as handle:
        handle.write(str(os.getpid()))
    process = None
    previous_report = None
    report_path = root / "batch-report.json"
    try:
        (root / ".studio-progress.json").unlink(missing_ok=True)
        inputs = root / "inputs"
        campaign_path = inputs / "campaign.json" if resume else native.prepare(
            plan, inputs, binaries, data["memory_budget_bytes"])
        marker = root / "studio-study.json"
        hashes = {p.name: native.digest(p) for p in inputs.iterdir() if p.is_file()}
        if resume:
            if hashes != native.read(marker).get("input_hashes"):
                raise ValueError("stored study inputs changed")
        else:
            batch._write_atomic(marker, {"schema": "pe-studio-study/v1",
                "identity": data["identity"], "input_hashes": hashes})
        campaign = batch.load_campaign(campaign_path)
        if report_path.exists():
            history = root / "report-history"
            history.mkdir(exist_ok=True)
            fd, name = tempfile.mkstemp(prefix="batch-report-", suffix=".json", dir=history)
            os.close(fd)
            previous_report = Path(name)
            try:
                report_path.replace(previous_report)
            except BaseException:
                previous_report.unlink(missing_ok=True)
                raise
        command = [sys.executable, str(Path(__file__).resolve()), "_worker", str(campaign_path), str(root)]
        process = start_worker(command)
        while process.poll() is None:
            if cancelled():
                stop_tree(process)
                break
            update(status(campaign, root, True))
            time.sleep(0.25)
        if not cancelled() and (process.returncode not in (0, 1) or not (root / "batch-report.json").is_file()):
            update(status(campaign, root, False))
            raise RuntimeError(f"Studio worker exited unexpectedly ({process.returncode})")
        result = status(campaign, root, False)
        update(result)
        return result
    finally:
        try:
            if process is not None:
                stop_tree(process)
            if previous_report is not None and previous_report.exists() and not report_path.exists():
                shutil.copy2(previous_report, report_path)
        finally:
            (root / ".studio-progress.json").unlink(missing_ok=True)
            lock.unlink(missing_ok=True)


def worker(campaign_path, root):
    campaign = batch.load_campaign(Path(campaign_path))
    progress_path = Path(root) / ".studio-progress.json"
    progress = {"campaign_id": campaign.campaign_id, "jobs": {}}

    def update(job_id, state):
        progress["jobs"][job_id] = state
        batch._write_atomic(progress_path, progress)

    batch._write_atomic(progress_path, progress)
    report = batch.run_campaign(Path(campaign_path), Path(root), progress=update)
    batch._write_atomic(Path(root) / "batch-report.json", report)
    return int(report["summary"]["failed_jobs"] != 0)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "_worker_wait":
        if sys.stdin.buffer.read(1) != b"1":
            sys.exit(2)
        sys.exit(worker(sys.argv[2], sys.argv[3]))
    if len(sys.argv) == 4 and sys.argv[1] == "_worker":
        sys.exit(worker(sys.argv[2], sys.argv[3]))
    from studio_board_studies_ui import launch
    launch()
