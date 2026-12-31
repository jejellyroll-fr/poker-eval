#!/usr/bin/env python3
"""Local Studio front end for the existing solver batch orchestrator."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks" / "solver"))
import batch_orchestrator as batch
import studio_plo4_adapter as native


def preview(plan, binaries, budget):
    if type(budget) is not int or budget <= 0:
        raise ValueError("memory budget must be positive")
    plan = Path(plan).resolve(strict=True)
    binaries = Path(binaries).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="studio-preview-") as directory:
        campaign = batch.load_campaign(native.prepare(plan, Path(directory).resolve(), binaries, budget))
        rows = []
        for job in campaign.jobs:
            config = native.read(job.game_manifest["action_tree"]["artifact"])
            report = native.preflight(config, budget)
            rows.append({"label": job.label, "board": config["board"],
                         "ranges": config["ranges"], "target_percent": config["target_percent"],
                         "threads": job.threads, "estimated_bytes": report["host_peak_bytes"],
                         "estimate_hash": report["estimate_hash"]})
    peak = max(row["estimated_bytes"] for row in rows)
    if peak > budget:
        raise ValueError("estimated memory exceeds budget")
    identity = batch.canonical_hash({"plan": native.digest(plan), "binaries": str(binaries),
        "lane": native.digest(binaries / "pe-plo4-lane-a"),
        "certify": native.digest(binaries / "pe-plo4-certify"), "budget": budget})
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
        elif not dirs:
            state = "queued"
        elif active and not (max(dirs, key=lambda p: p.name) / "orchestrator.log").exists():
            state = "running"
        else:
            state = "failed" if (max(dirs, key=lambda p: p.name) / "orchestrator.log").exists() else "interrupted"
        rows.append({"job_id": job.job_id, "label": job.label, "state": state, "attempts": len(dirs)})
    return {"schema": "pe-studio-batch-status/v1", "jobs": rows,
            "counts": {s: sum(r["state"] == s for r in rows)
                       for s in ("queued", "running", "complete", "censored", "interrupted", "failed")}}


def stop_tree(process):
    """Stop only descendants of our live worker, including separate sessions."""
    if process.poll() is not None:
        return
    stopped = []

    def freeze(pid):
        try:
            os.kill(pid, signal.SIGSTOP)
        except ProcessLookupError:
            return
        stopped.append(pid)
        listing = subprocess.check_output(["ps", "-axo", "pid=,ppid="], text=True)
        children = [int(parts[0]) for line in listing.splitlines()
                    if len(parts := line.split()) == 2 and int(parts[1]) == pid]
        for child in children:
            freeze(child)

    try:
        freeze(process.pid)
    finally:
        for pid in reversed(stopped):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        process.wait()


def run_study(plan, binaries, data, root, resume, cancelled, update):
    if os.name != "posix":
        raise ValueError("local cancellation requires POSIX")
    if preview(plan, binaries, data["memory_budget_bytes"])["identity"] != data["identity"]:
        raise ValueError("inputs changed after preview")
    root = prepare_root(root, data["identity"], resume)
    lock = root / ".studio-running"
    with lock.open("x") as handle:
        handle.write(str(os.getpid()))
    process = None
    try:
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
        process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "_worker",
                                    str(campaign_path), str(root)], start_new_session=True)
        while process.poll() is None:
            if cancelled():
                stop_tree(process)
                break
            update(status(campaign, root, True))
            time.sleep(0.25)
        result = status(campaign, root, False)
        update(result)
        return result
    finally:
        if process is not None:
            stop_tree(process)
        lock.unlink(missing_ok=True)


def worker(campaign_path, root):
    report = batch.run_campaign(Path(campaign_path), Path(root))
    batch._write_atomic(Path(root) / "batch-report.json", report)
    return int(report["summary"]["failed_jobs"] != 0)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "_worker":
        sys.exit(worker(sys.argv[2], sys.argv[3]))
    from studio_board_studies_ui import launch
    launch()
