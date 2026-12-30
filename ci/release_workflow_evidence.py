"""Summarize a complete GitHub Actions runs response for one pinned revision."""
import argparse
from datetime import datetime
import json
import re
from pathlib import Path

FIELDS = ("id", "name", "head_sha", "run_attempt", "created_at", "updated_at",
          "status", "conclusion", "html_url")


def summarize(document, revision, required, observed_at):
    if not re.fullmatch(r"[0-9a-f]{40}", revision) or not required or not observed_at:
        raise ValueError("a full revision, required workflows and observation time are required")
    try:
        datetime.strptime(observed_at, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as error:
        raise ValueError("observation time must be UTC") from error
    if len(set(required)) != len(required) or any(not name for name in required):
        raise ValueError("duplicate or empty required workflow")
    runs = document.get("workflow_runs")
    if not isinstance(runs, list) or document.get("total_count") != len(runs):
        raise ValueError("workflow response is incomplete; collect all pages")
    clean, ids = [], set()
    for run in runs:
        if any(field not in run for field in FIELDS):
            raise ValueError("workflow response lacks required fields")
        row = {field: run[field] for field in FIELDS}
        if row["head_sha"] != revision or row["id"] in ids:
            raise ValueError("mixed revisions or duplicate workflow run")
        if not isinstance(row["run_attempt"], int) or row["run_attempt"] < 1:
            raise ValueError("invalid run attempt")
        ids.add(row["id"])
        clean.append(row)
    clean.sort(key=lambda row: (row["created_at"], row["run_attempt"], row["id"]))
    gates = {}
    for name in sorted(required):
        candidates = [row for row in clean if row["name"] == name]
        if not candidates:
            gates[name] = {"verdict": "missing"}
            continue
        latest = candidates[-1]
        if len(candidates) > 1 and candidates[-2]["created_at"] == latest["created_at"]:
            gates[name] = {"verdict": "ambiguous"}
            continue
        verdict = ("pending" if latest["status"] != "completed" else
                   "passed" if latest["conclusion"] == "success" else "not_passed")
        gates[name] = {"verdict": verdict, "run_id": latest["id"],
                       "conclusion": latest["conclusion"], "status": latest["status"],
                       "url": latest["html_url"]}
    return {"schema": "pe-release-workflow-evidence/v1", "revision": revision,
            "observed_at": observed_at, "scope": "workflow conclusions only; job and artifact gates remain separate",
            "required_workflows": gates, "workflow_gate_passed": all(
                gate["verdict"] == "passed" for gate in gates.values()), "runs": clean}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="GitHub Actions runs API JSON")
    parser.add_argument("--revision", required=True)
    parser.add_argument("--observed-at", required=True, help="UTC observation timestamp")
    parser.add_argument("--require", action="append", required=True, help="exact workflow name")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = summarize(json.loads(args.input.read_text()), args.revision, args.require, args.observed_at)
        args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    except (OSError, ValueError, TypeError) as error:
        parser.exit(1, f"{error}\n")
    return 0 if report["workflow_gate_passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
