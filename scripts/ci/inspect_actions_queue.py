#!/usr/bin/env python3
"""Capture a bounded, read-only GitHub Actions queue snapshot."""

import argparse
import collections
import datetime
import json
import re
import subprocess
from pathlib import Path


def timestamp(value):
    return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))


def age_seconds(value, observed):
    return max(0, (observed - timestamp(value)).total_seconds()) if value else None


def summarize_run(run, jobs, observed):
    rows = []
    for job in jobs:
        steps = job.get("steps") or []
        # GitHub can populate started_at while a job is still queued.
        # Treat status and actual runner/step evidence as separate fields.
        rows.append({"id": job["id"], "name": job["name"], "status": job["status"],
                     "conclusion": job.get("conclusion"), "runner_assigned": bool(job.get("runner_id")),
                     "step_count": len(steps), "age_since_created_seconds": age_seconds(job.get("created_at"), observed),
                     "started_at": job.get("started_at")})
    return {"id": run["id"], "name": run["name"], "status": run["status"],
            "conclusion": run.get("conclusion"), "head_sha": run["head_sha"],
            "created_at": run["created_at"], "age_since_created_seconds": age_seconds(run["created_at"], observed),
            "jobs": rows}


def fetch(repo, path):
    result = subprocess.run(["gh", "api", f"repos/{repo}/{path}"], capture_output=True,
                            text=True, check=True, timeout=60)  # nosec B603
    return json.loads(result.stdout)


def snapshot(repo, run_ids, limit=100):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) or not 1 <= limit <= 1000:
        raise ValueError("invalid repository or sample limit")
    observed = datetime.datetime.now(datetime.timezone.utc)
    queued, total = [], None
    for page in range(1, (limit + 99) // 100 + 1):
        data = fetch(repo, f"actions/runs?status=queued&per_page=100&page={page}")
        total = data["total_count"]
        queued.extend(data["workflow_runs"])
        if len(data["workflow_runs"]) < 100:
            break
    queued = queued[:limit]
    active = fetch(repo, "actions/runs?status=in_progress&per_page=1")["total_count"]
    selected = []
    for run_id in run_ids:
        if not str(run_id).isdigit():
            raise ValueError("invalid run ID")
        run = fetch(repo, f"actions/runs/{run_id}")
        jobs, page = [], 1
        while True:
            data = fetch(repo, f"actions/runs/{run_id}/jobs?per_page=100&page={page}")
            jobs.extend(data["jobs"])
            if len(jobs) >= data["total_count"]:
                break
            if not data["jobs"]:
                raise ValueError(f"incomplete job listing for run {run_id}")
            page += 1
            if page > 100:
                raise ValueError("job listing exceeded page limit")
        selected.append(summarize_run(run, jobs, observed))
    return {"schema": "pe-actions-queue-snapshot/v1", "repository": repo,
            "observed_at": observed.isoformat(), "queued_run_total": total,
            "in_progress_run_total": active, "queued_sample_size": len(queued),
            "queued_sample_by_workflow": dict(sorted(collections.Counter(r["name"] for r in queued).items())),
            "selected_runs": selected,
            "scope": "Run ages are time since creation, not measured runner wait. API counts may change during collection."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--run", type=int, action="append", default=[])
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = snapshot(args.repo, args.run, args.limit)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True)
        output.write("\n")


if __name__ == "__main__":
    main()
