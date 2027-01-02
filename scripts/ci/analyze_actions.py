#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Fetch and analyse GitHub Actions telemetry. Standard library only.

    analyze_actions.py fetch --repo OWNER/NAME --out DIR [sampling options]
    analyze_actions.py analyze --data DIR [--json FILE] [--markdown FILE]

``fetch`` talks to GitHub through ``gh api`` and keeps only the fields the
analysis needs: no actor, commit message, title or e-mail address is stored.
``analyze`` is offline and deterministic for a given data directory.

Definitions
  set          runs sharing a head SHA, event, branch and pull-request number.
  ran          a job that was given a runner (runner_id set, or has steps).
  no_runner    a job that concluded without ever getting a runner. It is not
               compute time and its timestamps are not execution timestamps.
  skipped      a job whose ``if:`` was false. Neither of the above.
  queue        started_at - created_at of a job that ran.
  execution    completed_at - started_at of a job that ran.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import itertools
import json
import math
import re
import subprocess
import sys
import urllib.parse
from pathlib import Path

REQUIRED_CHECKS = (
    "Linux GCC",
    "Linux Clang",
    "Windows MSVC",
    "Windows MinGW",
    "Native Tests (ubuntu-24.04-arm)",
    "Release Build & Tests",
    "ASan + UBSan (full suite)",
)

RUN_FIELDS = (
    "id", "name", "path", "event", "status", "conclusion", "head_sha",
    "head_branch", "run_number", "run_attempt", "created_at",
    "run_started_at", "updated_at",
)
JOB_FIELDS = (
    "id", "run_id", "run_attempt", "name", "status", "conclusion",
    "created_at", "started_at", "completed_at", "runner_id", "runner_name",
    "labels",
)
STEP_FIELDS = ("number", "name", "conclusion", "started_at", "completed_at")

# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------


def sanitize_message(text):
    """Remove logins and addresses from a check-run annotation."""
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "<email>", text or "")
    return re.sub(r"@[A-Za-z0-9][A-Za-z0-9_-]*(\[bot\])?", "<user>", text)


def pick(obj, fields):
    return {key: obj.get(key) for key in fields}


def trim_job(job):
    out = pick(job, JOB_FIELDS)
    out["steps"] = [pick(step, STEP_FIELDS) for step in job.get("steps") or []]
    return out


class Api:
    """Thin ``gh api`` wrapper that counts calls and stops before the limit."""

    def __init__(self, repo, max_calls):
        self.base = f"repos/{repo}"
        self.max_calls = max_calls
        self.calls = 0

    def get(self, path, **params):
        if self.calls >= self.max_calls:
            raise SystemExit(f"call budget of {self.max_calls} exhausted")
        self.calls += 1
        url = f"{self.base}/{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        proc = subprocess.run(["gh", "api", url], capture_output=True,
                              text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"gh api {url}: {proc.stderr.strip()}")
        return json.loads(proc.stdout)

    def paged(self, path, key, max_pages=10, **params):
        for page in range(1, max_pages + 1):
            data = self.get(path, per_page=100, page=page, **params)
            items = data[key] if key else data
            yield from items
            if len(items) < 100:
                return
        raise SystemExit(
            f"listing of {path} still full after {max_pages} pages: it would "
            "be truncated; narrow --since/--until")


def spread(items, count):
    """Pick ``count`` items evenly across a list, keeping its order."""
    if count <= 0 or not items:
        return []
    if len(items) <= count:
        return list(items)
    step = len(items) / count
    return [items[int(i * step)] for i in range(count)]


def distinct_shas(runs):
    ordered = sorted(runs, key=lambda r: (r["created_at"], r["id"]))
    return list(dict.fromkeys(r["head_sha"] for r in ordered))


def load_runs(path):
    runs = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                run = json.loads(line)
                runs[run["id"]] = run
    return runs


SELECTION = ("repo", "since", "until", "green", "cancelled", "failed", "push",
             "schedule", "branch")


def check_selection(out, args):
    """Refuse to add one selection of runs to another one's directory.

    Fetching the same selection again resumes where it stopped.
    """
    wanted = {name: getattr(args, name) for name in SELECTION}
    path = out / "selection.json"
    if path.exists():
        if json.loads(path.read_text()) != wanted:
            raise SystemExit(f"{out} holds another selection; use a new --out")
    elif (out / "runs.jsonl").exists():
        raise SystemExit(f"{out} holds runs of an unknown selection; "
                         "use a new --out")
    path.write_text(json.dumps(wanted, indent=1, sort_keys=True) + "\n")


def fetch(args):
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    check_selection(out, args)
    api = Api(args.repo, args.max_calls)
    runs = load_runs(out / "runs.jsonl")
    manifest_path = out / "sample.json"
    manifest = (json.loads(manifest_path.read_text())
                if manifest_path.exists() else {})
    # Without dates, ask for no window: "None..None" matches nothing.
    window = ({"created": f"{args.since}..{args.until}"}
              if args.since and args.until else {})

    wanted = {}  # (sha, event) -> sampling stratum

    def want(shas, event, stratum):
        for sha in shas:
            wanted.setdefault((sha, event), stratum)

    if args.green:
        found = api.paged("actions/workflows/ci.yml/runs", "workflow_runs",
                          event="pull_request", status="success",
                          **window)
        want(spread(distinct_shas(found), args.green), "pull_request",
             "green-candidate")
    if args.cancelled:
        found = api.paged("actions/workflows/ci.yml/runs", "workflow_runs",
                          event="pull_request", status="cancelled",
                          **window)
        want(spread(distinct_shas(found), args.cancelled), "pull_request",
             "cancelled-candidate")
    if args.failed:
        found = api.paged("actions/workflows/ci.yml/runs", "workflow_runs",
                          event="pull_request", status="failure",
                          **window)
        want(spread(distinct_shas(found), args.failed), "pull_request",
             "failed-candidate")
    if args.push:
        found = api.paged("actions/workflows/ci.yml/runs", "workflow_runs",
                          event="push", branch="master", **window)
        want(spread(distinct_shas(found), args.push), "push", "master-push")
    if args.schedule:
        found = api.paged("actions/workflows/ci.yml/runs", "workflow_runs",
                          event="schedule", **window)
        want(distinct_shas(found)[-args.schedule:], "schedule", "schedule")
    for branch in args.branch:
        found = api.paged("actions/runs", "workflow_runs", branch=branch,
                          **window)
        for run in found:
            wanted[(run["head_sha"], run["event"])] = f"branch:{branch}"

    listed = {}  # sha -> raw runs
    for (sha, event), stratum in wanted.items():
        if sha not in listed:
            listed[sha] = list(api.paged("actions/runs", "workflow_runs",
                                         head_sha=sha))
        members = [r for r in listed[sha] if r["event"] == event]
        manifest[f"{sha}:{event}"] = stratum
        for raw in members:
            have = runs.get(raw["id"])
            if (have and have["run_attempt"] == raw["run_attempt"]
                    and have["status"] == "completed"):
                have["pull_request_numbers"] = sorted({p["number"] for p in raw.get("pull_requests") or []})
                continue
            run = pick(raw, RUN_FIELDS)
            run["pull_request_numbers"] = sorted({p["number"] for p in raw.get("pull_requests") or []})
            run["jobs"] = [trim_job(j) for j in api.paged(
                f"actions/runs/{raw['id']}/jobs", "jobs", filter="all")]
            runs[run["id"]] = run
        print(f"{api.calls} calls, {len(runs)} runs", file=sys.stderr)
        write_runs(out / "runs.jsonl", runs)
        manifest_path.write_text(json.dumps(manifest, indent=1,
                                            sort_keys=True) + "\n")

    if args.annotations:
        fetch_annotations(api, out, runs, args.annotations)
    print(f"done: {len(runs)} runs, {len(manifest)} sets, {api.calls} calls",
          file=sys.stderr)


def write_runs(path, runs):
    with path.open("w") as handle:
        for run_id in sorted(runs):
            handle.write(json.dumps(runs[run_id], sort_keys=True) + "\n")


def fetch_annotations(api, out, runs, per_group):
    """Annotations of a few cancelled jobs per (head branch or SHA)."""
    path = out / "annotations.jsonl"
    seen = set()
    if path.exists():
        seen = {json.loads(line)["job_id"]
                for line in path.read_text().splitlines() if line}
    taken = collections.Counter()
    with path.open("a") as handle:
        for run in sorted(runs.values(), key=lambda r: r["id"]):
            key = (run["head_sha"], run["event"])
            for job in run["jobs"]:
                if job["conclusion"] != "cancelled" or taken[key] >= per_group:
                    continue
                taken[key] += 1
                if job["id"] in seen:
                    continue
                notes = api.get(f"check-runs/{job['id']}/annotations")
                handle.write(json.dumps({
                    "job_id": job["id"],
                    "run_id": run["id"],
                    "messages": [sanitize_message(n.get("message"))
                                 for n in notes],
                }, sort_keys=True) + "\n")


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------


def parse_time(text):
    if not text:
        return None
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


def seconds(start, end):
    try:
        a, b = parse_time(start), parse_time(end)
        if a is None or b is None or b < a:
            return None
        return (b - a).total_seconds()
    except (TypeError, ValueError):
        return None


def percentile(values, fraction):
    """Nearest-rank percentile; None when there is no value."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(fraction * len(ordered)))
    return ordered[rank - 1]


def median(values):
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def stats(values, digits=1):
    """Summary in minutes of a list of seconds. p95 needs n >= 20."""
    def mins(value):
        return None if value is None else round(value / 60, digits)

    return {
        "n": len(values),
        "median_min": mins(median(values)),
        "mean_min": mins(sum(values) / len(values)) if values else None,
        "p95_min": mins(percentile(values, 0.95)) if len(values) >= 20 else None,
        "min_min": mins(min(values)) if values else None,
        "max_min": mins(max(values)) if values else None,
    }


def job_state(job):
    if job.get("conclusion") == "skipped":
        return "skipped"
    if job.get("conclusion") is None:
        return "pending"
    if job.get("runner_id") or job.get("steps"):
        return "ran"
    return "no_runner"


def job_os(job):
    labels = " ".join(job.get("labels") or []).lower()
    if "windows" in labels:
        return "windows"
    if "macos" in labels:
        return "macos-intel" if "intel" in labels else "macos-arm64"
    if "ubuntu" in labels:
        return "linux-arm64" if "arm" in labels else "linux-x64"
    return "unknown"


GENERIC_STEPS = (
    (r"^(Set up job|Complete job|Initialize containers|Stop containers)$",
     "setup"),
    ((r"^(Post )?(Run actions/|Checkout|Setup Python|Set up Python|Setup CMake|"
     r"Run actions/checkout|Run actions/setup-python|Run jwlawson/)"), "setup"),
    (r"^Post ", "setup"),
    (r"^(Install |Set up MSVC)", "install"),
    ((r"^(Upload |Retain |Publish |Generate Performance Report|"
     r"Create Benchmark Report)"), "report"),
)

# Exact (workflow file, step name) -> category. "mixed" steps build and test in
# one command, so their time cannot be split from step timings.
STEP_CATEGORIES = {
    "ci.yml": {
        "Set up ccache": "setup",
        "ccache statistics": "report",
        "Check the workflow concurrency rules": "test",
        "Configure Release Build": "configure",
        "Configure": "configure",
        "Configure Experimental API Build": "configure",
        "Configure Debug + Sanitizers": "configure",
        "Configure Optimized Build": "configure",
        "Configure native test build": "configure",
        "Configure portable build": "configure",
        "Configure parity build": "configure",
        "Build": "build",
        "Build Experimental API": "build",
        "Build with Sanitizers": "build",
        "Build native test build": "build",
        "Build portable build": "build",
        "Build parity targets": "build",
        "Compute benchmark regression guard": "mixed",
        "Build and run them": "mixed",
        "Run Core Regression Tests": "test",
        "Run Full Test Suite": "test",
        "Run Wide Sweep Residues": "test",
        "Run PLO4 Turn Fingerprint": "test",
        "Performance Benchmark (Quiet Mode)": "test",
        "Run native test suite": "test",
        "Test Experimental API": "test",
        "Test runtime dispatch and runtime probing": "test",
        "Run CPU backend parity": "test",
        "Run GPU parity when a runner is available": "test",
        "Verify the experimental API was actually built": "other",
        "Verify no ISA flag leaked into global compile flags": "test",
        "Check every test source has a CMake entry": "other",
        "Run Core Regression Tests with Sanitizers": "test",
        "Run Full Test Suite with Sanitizers": "test",
        "Run Stable C API Tests": "test",
        "Run Hi/Lo Optimization Test": "test",
        "Run 7\u21925 Performance Test": "test",
    },
    "omaha-turn-regression.yml": {
        "Configure the terminal build": "configure",
        "Build the turn benchmark": "build",
        "Price the reference turn": "test",
    },
    "solver-benchmark-smoke.yml": {
        "Configure solver-only build": "configure",
        "Build product solver": "build",
        "Build PLO4 river microbenchmark": "build",
        "Validate benchmark runner": "test",
        "Validate work-priority benchmark": "test",
        "Run PLO4 river baseline twice": "test",
        "Run PLO4 turn time-to-target smoke": "test",
        "Verify DCFR schedules change the solve": "test",
        "Run deterministic structural smoke corpus twice": "test",
        "Run learned-policy smoke twice": "test",
        "Verify learned-policy smoke updated strategy": "test",
    },
    "solver-oracle-mutations.yml": {
        "Check campaign syntax": "test",
        "Run source mutation campaign": "mixed",
    },
    "licensing-inventory.yml": {
        "Test the change-impact planner (normal, -O and -OO)": "test",
        "Change-impact plan (shadow, informational)": "report",
        "Validate manifest and report tracked-file drift": "test",
        "Validate CMake source-area coverage": "test",
        "Validate research image license-leads report": "test",
        "Validate generated SPDX source inventory": "test",
        "Build a source archive for artifact SBOM verification": "other",
        "Generate and validate the source archive SBOM": "test",
        "Run licensing inventory regression fixtures": "test",
    },
    "release.yml": {
        "Build": "mixed",
        "Build in FreeBSD VM": "mixed",
        "Build Wheels via cibuildwheel": "mixed",
        "Configure CMake": "configure",
        "Configure CMake for Linux ARM64": "configure",
        "Configure CMake for Windows ARM64": "configure",
        "Package (Unix)": "other",
        "Package (Windows)": "other",
        "Package Linux ARM64": "other",
        "Package Windows ARM64": "other",
        "Download build outputs for validation": "other",
        "Verify notices and generate SBOMs for every package archive": "test",
    },
    "cmake.yml": {
        "Set up ccache": "setup",
        "ccache statistics": "report",
        "Python tests (inventory, -O and -OO)": "test",
        "Configure CMake": "configure",
        "Configure MinGW environment": "configure",
        "Add MinGW build DLLs to PATH": "other",
        "Build": "build",
        "Stress Linux crash regressions": "test",
        "Test": "test",
    },
    "infra-sanitizers.yml": {
        "Set up ccache": "setup",
        "ccache statistics": "report",
        "Configure (ASan + UBSan, Debug)": "configure",
        "Configure (Release)": "configure",
        "Build": "build",
        "Smoke pass (core regression)": "test",
        "Full test suite under sanitizers": "test",
        "Run short solve under Valgrind": "test",
        "Run cppcheck": "test",
    },
    "examples-build.yml": {
        "Configure (examples)": "configure",
        "Build examples": "build",
        "Run pe_minimal": "test",
        "Run pe_round_smoke_test": "test",
    },
    "gpu-build.yml": {
        "Configure": "configure",
        "Verify the OpenCL backend is actually built": "other",
        "Build": "build",
        "Check the OpenCL objects were produced": "other",
    },
    "gpu-cuda-build.yml": {
        "Configure": "configure",
        "Verify the CUDA backend is actually configured": "other",
        "Build": "build",
        "Check the CUDA objects were produced": "other",
        "Link against the CUDA libraries": "build",
    },
    "gui-build.yml": {
        "Build GUI against sdl2-compat (macOS)": "build",
        "Headless launch smoke": "test",
        "Headless launch smoke (sdl2-compat)": "test",
        "Check the selected SDL2 (macOS)": "other",
        "Configure": "configure",
        "Build GUI": "build",
        "Stage SDL2.dll (Windows)": "other",
        "Check binary": "test",
        "Headless usage smoke": "test",
    },
    "install-test.yml": {
        "Configure": "configure",
        "Configure consumer (find_package)": "configure",
        "Verify OpenMP was actually enabled": "other",
        "Build": "build",
        "Build consumer": "build",
        "Install": "other",
        "Check the installed artifacts are shared libraries": "test",
        "Run consumer": "test",
        "Configure (examples)": "configure",
        "Build examples": "build",
        "Run pe_minimal": "test",
        "Run pe_round_smoke_test": "test",
    },
    "install-test-static.yml": {
        "Configure (static)": "configure",
        "Configure consumer (find_package)": "configure",
        "Build": "build",
        "Build consumer": "build",
        "Install": "other",
        "Check the installed artifacts are static archives": "test",
        "Run consumer": "test",
    },
    "release-check.yml": {
        "Build wheel via cibuildwheel": "mixed",
        "Build in FreeBSD VM": "mixed",
        "Verify built wheel license and notice files": "test",
        "Verify FreeBSD archive license and notice files": "test",
    },
    "macos-arm64.yml": {
        "Configure CMake": "configure",
        "Configure native test build": "configure",
        "Build": "build",
        "Build native test build": "build",
        "Test": "test",
        "Run native test suite": "test",
        "Build wheel via cibuildwheel": "mixed",
        "Build GUI against sdl2-compat": "build",
        "Headless launch smoke (sdl2-compat)": "test",
    },
    "ccache-measure.yml": {
        "Test the cache module": "test",
        "Measure": "mixed",
    },
}


def step_category(workflow, name):
    exact = STEP_CATEGORIES.get(workflow, {}).get(name)
    if exact:
        return exact
    for pattern, category in GENERIC_STEPS:
        if re.search(pattern, name):
            return category
    return "unclassified"


def workflow_file(run):
    return (run.get("path") or "?").split("@")[0].rsplit("/", 1)[-1]


def job_name(name):
    """Shorten the generated name of an unnamed matrix leg to its first value."""
    # GitHub cuts a long generated name with "..." instead of closing it.
    return re.sub(r"^([\w-]+ \([^,()]+), .*(\)|\.\.\.)$", r"\1)", name,
                  flags=re.DOTALL)


def unique_jobs(run):
    """Jobs across attempts, without the copies a partial re-run makes."""
    seen, out = set(), []
    for job in sorted(run.get("jobs") or [],
                      key=lambda j: (j.get("run_attempt") or 1, j["id"])):
        if job_state(job) == "ran":
            key = (job["name"], job.get("started_at"), job.get("completed_at"),
                   job.get("runner_name"))
            if key in seen:
                continue
            seen.add(key)
        out.append(job)
    return out


def analyze_set(runs, required=REQUIRED_CHECKS):
    """Metrics of one set of runs for one revision and pull request."""
    runs = sorted(runs, key=lambda r: (r["created_at"], r["id"]))
    start = runs[0]["created_at"]
    rerun = any((r.get("run_attempt") or 1) > 1 for r in runs)
    jobs = [(workflow_file(r), j) for r in runs for j in unique_jobs(r)]
    states = collections.Counter(job_state(j) for _, j in jobs)

    compute = collections.Counter()
    per_config = collections.Counter()
    queue = []
    steps = collections.Counter()
    step_timing_complete = True
    ends = []
    compiling = 0
    for wf, job in jobs:
        # A job dropped without a runner costs no compute, but the set was not
        # over before GitHub gave up on it.
        if job_state(job) == "no_runner" and job.get("completed_at"):
            ends.append(job["completed_at"])
        if job_state(job) != "ran":
            continue
        if not job.get("steps"):
            step_timing_complete = False
        duration = seconds(job.get("started_at"), job.get("completed_at")) or 0.0
        compute[job_os(job)] += duration
        per_config[f"{wf} :: {job_name(job['name'])}"] += duration
        waited = seconds(job.get("created_at"), job.get("started_at"))
        if waited is not None:
            queue.append(waited)
        if job.get("completed_at"):
            ends.append(job["completed_at"])
        compiling += any(
            step_category(wf, step["name"]) in ("build", "mixed")
            and step.get("conclusion") == "success"
            for step in job.get("steps") or [])
        for step in job.get("steps") or []:
            if step.get("conclusion") == "skipped":
                continue
            spent = seconds(step.get("started_at"), step.get("completed_at"))
            if spent is not None:
                steps[step_category(wf, step["name"])] += spent
            else:
                step_timing_complete = False

    # Resolve successive attempts of one job, while rejecting names shared
    # by different runs or by multiple jobs in the same attempt.
    named_checks = collections.defaultdict(list)
    for _, job in jobs:
        if job["name"] in required:
            named_checks[job["name"]].append(job)
    checks, ambiguous = {}, []
    for name, matches in named_checks.items():
        runs_for_name = {j.get("run_id") for j in matches}
        attempts = collections.defaultdict(list)
        for job in matches:
            attempts[job.get("run_attempt") or 1].append(job)
        if len(runs_for_name) != 1 or any(len(group) != 1 for group in attempts.values()):
            ambiguous.append(name)
        else:
            checks[name] = attempts[max(attempts)][0]
    ambiguous.sort()
    required_ok = (len(checks) == len(required) and all(
        j.get("conclusion") == "success" for j in checks.values()))
    ttr = last = last_queue = last_exec = None
    if required_ok and not rerun and all(j.get("completed_at") for j in checks.values()):
        last_job = max(checks.values(), key=lambda j: j["completed_at"])
        ttr = seconds(start, last_job["completed_at"])
        last = last_job["name"]
        last_queue = seconds(last_job.get("created_at"), last_job.get("started_at"))
        last_exec = seconds(last_job.get("started_at"), last_job.get("completed_at"))

    conclusions = [r.get("conclusion") for r in runs]
    if any(c is None for c in conclusions):
        klass = "in_progress"
    elif all(c in ("success", "skipped") for c in conclusions):
        klass = "all_success"
    elif required_ok:
        klass = "required_ok_other_not"
    elif "cancelled" in conclusions:
        klass = "cancelled"
    else:
        klass = "failed"

    return {
        "head_sha": runs[0]["head_sha"],
        "head_branch": runs[0].get("head_branch"),
        "event": runs[0]["event"],
        "created_at": start,
        "class": klass,
        "rerun": rerun,
        "workflows": len({workflow_file(r) for r in runs}),
        "runs": len(runs),
        "run_conclusions": dict(collections.Counter(
            c or "pending" for c in conclusions)),
        "jobs": len(jobs),
        "job_states": dict(states),
        "runnable_jobs": len(jobs) - states["skipped"],
        "jobs_by_os": dict(collections.Counter(
            job_os(j) for _, j in jobs if job_state(j) != "skipped")),
        "compiling_jobs": compiling,
        "compute_s": sum(compute.values()),
        "compute_s_by_os": dict(compute),
        "compute_s_by_config": dict(per_config),
        "queue_s": queue,
        "step_s": dict(steps),
        "step_timing_complete": step_timing_complete,
        "duration_s": seconds(start, max(ends)) if ends and not rerun else None,
        "required_ok": required_ok,
        "ambiguous_required_checks": ambiguous,
        "time_to_required_s": ttr,
        "last_required": last,
        "last_required_queue_s": last_queue,
        "last_required_exec_s": last_exec,
    }


def group_sets(runs):
    sets = collections.defaultdict(list)
    for run in runs:
        numbers = run.get("pull_request_numbers") or []
        # A branch and SHA can be shared by multiple PRs. Unknown or ambiguous
        # associations must not combine checks from different workflow runs.
        identity = (numbers[0] if len(numbers) == 1 else f"unknown:{run['id']}") if run["event"] == "pull_request" else ""
        sets[(run["head_sha"], run["event"], run.get("head_branch") or "", identity)].append(run)
    return sets


def comparison_exclusions(runs, result):
    """Reasons an observed set cannot support a first-attempt comparison.

    This checks the runs present in the collection. It cannot establish that
    GitHub has already created every path-filtered workflow for the commit.
    """
    reasons = set()
    if result["rerun"]:
        reasons.add("rerun")
    if not result["required_ok"]:
        reasons.add("required_checks_not_successful")
    if result.get("ambiguous_required_checks"):
        reasons.add("ambiguous_required_check_names")
    for run in runs:
        if run["event"] == "pull_request" and len(run.get("pull_request_numbers") or []) != 1:
            reasons.add("unknown_pull_request")
        if any(j.get("run_attempt") != 1 or j.get("run_id") != run["id"]
               for j in run.get("jobs") or []):
            reasons.add("job_attempt_mismatch")
        if run.get("status") != "completed" or run.get("conclusion") != "success":
            reasons.add("run_not_successful")
        if not run.get("jobs"):
            reasons.add("missing_jobs")
        for job in unique_jobs(run):
            if job.get("conclusion") == "skipped":
                continue
            if (job.get("status") != "completed" or
                    job.get("conclusion") != "success" or job_state(job) != "ran"):
                reasons.add("job_not_successfully_run")
            start = job.get("started_at")
            end = job.get("completed_at")
            if seconds(start, end) is None:
                reasons.add("invalid_execution_timing")
            if seconds(job.get("created_at"), start) is None:
                reasons.add("invalid_queue_timing")
            steps = job.get("steps") or []
            if not steps or any(s.get("conclusion") != "skipped" and
                                seconds(s.get("started_at"), s.get("completed_at")) is None for s in steps):
                reasons.add("invalid_step_timing")
    return sorted(reasons)


def workflow_inventory_index(manifest):
    """Validate an explicitly supplied, revision-bound workflow expectation."""
    if (not isinstance(manifest, dict) or manifest.get("schema") != "actions-workflow-inventory/v1"
            or not isinstance(manifest.get("sets"), list)):
        raise ValueError("unsupported workflow inventory")
    index = {}
    for row in manifest.get("sets", []):
        if not isinstance(row, dict):
            raise ValueError("invalid workflow inventory entry")
        sha, revision = row.get("head_sha"), row.get("rules_revision")
        event, branch, pr = row.get("event"), row.get("head_branch"), row.get("pull_request_number")
        workflows = row.get("workflows")
        if (not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha) or
                not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision) or
                event not in ("pull_request", "push", "schedule") or not isinstance(branch, str) or not branch or
                (event == "pull_request" and (type(pr) is not int or pr < 1)) or
                (event != "pull_request" and pr is not None) or
                not isinstance(workflows, list) or not workflows or
                any(not isinstance(w, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+\.ya?ml", w)
                    for w in workflows) or len(set(workflows)) != len(workflows)):
            raise ValueError("invalid workflow inventory entry")
        key = (sha, event, branch, pr if pr is not None else "")
        if key in index:
            raise ValueError("duplicate workflow inventory set")
        index[key] = (revision, set(workflows))
    if not index:
        raise ValueError("empty workflow inventory")
    return index


def reconcile_workflows(runs, expected):
    """Compare observed workflow paths with the declared inventory for one set."""
    if expected is None:
        return {"status": "unverified", "reason": "no_inventory"}
    revision, wanted = expected
    counts = collections.Counter(
        workflow_file(run) if re.fullmatch(r"\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml",
                                          (run.get("path") or "").split("@")[0]) else "?"
        for run in runs)
    missing, unexpected = sorted(wanted - counts.keys()), sorted(counts.keys() - wanted)
    duplicates = sorted(name for name, count in counts.items() if count != 1)
    return {"status": "matched" if not (missing or unexpected or duplicates) else "mismatch",
            "rules_revision": revision, "missing": missing, "unexpected": unexpected,
            "duplicate_workflows": duplicates}


def aggregate(sets):
    """Statistics over a list of ``analyze_set`` results."""
    n = len(sets)
    if not n:
        return {"n_sets": 0}
    jobs = sum(s["jobs"] for s in sets)
    runnable = sum(s["runnable_jobs"] for s in sets)
    no_runner = sum(s["job_states"].get("no_runner", 0) for s in sets)
    runs = sum(s["runs"] for s in sets)
    cancelled = sum(s["run_conclusions"].get("cancelled", 0) for s in sets)
    os_names = sorted({k for s in sets for k in s["jobs_by_os"]})
    cats = sorted({k for s in sets for k in s["step_s"]})
    configs = sorted({k for s in sets for k in s["compute_s_by_config"]})
    lasts = collections.Counter(
        s["last_required"] for s in sets if s["last_required"])
    return {
        "n_sets": n,
        "first_created": min(s["created_at"] for s in sets),
        "last_created": max(s["created_at"] for s in sets),
        "workflows_per_set": {
            "median": median([s["workflows"] for s in sets]),
            "min": min(s["workflows"] for s in sets),
            "max": max(s["workflows"] for s in sets)},
        "runnable_jobs_per_set": {
            "median": median([s["runnable_jobs"] for s in sets]),
            "min": min(s["runnable_jobs"] for s in sets),
            "max": max(s["runnable_jobs"] for s in sets)},
        "jobs_per_set_by_os": {
            k: median([s["jobs_by_os"].get(k, 0) for s in sets])
            for k in os_names},
        "compiling_jobs_per_set": median([s["compiling_jobs"] for s in sets]),
        "total_jobs": jobs,
        "total_runnable_jobs": runnable,
        "no_runner_jobs": no_runner,
        "no_runner_rate": round(no_runner / runnable, 4) if runnable else None,
        "total_runs": runs,
        "cancelled_runs": cancelled,
        "run_cancellation_rate": round(cancelled / runs, 4),
        "compute": stats([s["compute_s"] for s in sets]),
        "compute_by_os": {
            k: stats([s["compute_s_by_os"].get(k, 0.0) for s in sets])
            for k in os_names},
        "queue_per_job": stats([q for s in sets for q in s["queue_s"]], 2),
        "steps_measured_sets": sum(s["step_timing_complete"] for s in sets),
        "steps_mean_min_per_set": {
            k: (round(sum(s["step_s"].get(k, 0) for s in sets if s["step_timing_complete"])
                      / sum(s["step_timing_complete"] for s in sets) / 60, 1)
                if any(s["step_timing_complete"] for s in sets) else None) for k in cats},
        "duration": stats([s["duration_s"] for s in sets
                           if s["duration_s"] is not None]),
        "time_to_required": stats([s["time_to_required_s"] for s in sets
                                   if s["time_to_required_s"] is not None]),
        "last_required_check": dict(lasts.most_common()),
        "last_required_queue": stats(
            [s["last_required_queue_s"] for s in sets
             if s["last_required_queue_s"] is not None]),
        "last_required_exec": stats(
            [s["last_required_exec_s"] for s in sets
             if s["last_required_exec_s"] is not None]),
        "configs": {
            k: stats([s["compute_s_by_config"][k] for s in sets
                      if k in s["compute_s_by_config"]], 2)
            for k in configs},
    }


def config_timings(runs):
    """Per job configuration: queue, execution and per-category step medians.

    Only successful jobs, so that a cancelled build does not shorten a median.
    """
    data = collections.defaultdict(lambda: collections.defaultdict(list))
    for run in runs:
        wf = workflow_file(run)
        for job in unique_jobs(run):
            if job_state(job) != "ran" or job.get("conclusion") != "success":
                continue
            steps = job.get("steps") or []
            execution = seconds(job.get("started_at"), job.get("completed_at"))
            queue = seconds(job.get("created_at"), job.get("started_at"))
            if (execution is None or queue is None or not steps or any(
                    s.get("conclusion") != "skipped" and
                    seconds(s.get("started_at"), s.get("completed_at")) is None for s in steps)):
                continue
            entry = data[f"{wf} :: {job_name(job['name'])}"]
            entry["execution"].append(execution)
            entry["queue"].append(queue)
            cats = collections.Counter()
            for step in job.get("steps") or []:
                if step.get("conclusion") != "skipped":
                    cats[step_category(wf, step["name"])] += seconds(
                        step.get("started_at"), step.get("completed_at")) or 0.0
            for cat in ("install", "configure", "build", "test", "mixed"):
                entry[cat].append(cats.get(cat, 0.0))
    return {key: {name: stats(vals, 2) for name, vals in entry.items()}
            for key, entry in sorted(data.items())}


def cancel_clusters(runs, gap=120):
    """Group cancelled runs that ended within ``gap`` seconds of each other."""
    done = sorted((r for r in runs if r.get("conclusion") == "cancelled"),
                  key=lambda r: (r["updated_at"], r["id"]))
    clusters = []
    for run in done:
        if clusters and seconds(clusters[-1][-1]["updated_at"],
                                run["updated_at"]) <= gap:
            clusters[-1].append(run)
        else:
            clusters.append([run])
    out = []
    for group in clusters:
        jobs = [j for r in group for j in r.get("jobs") or []
                if j.get("conclusion") == "cancelled"]
        out.append({
            "from": group[0]["updated_at"],
            "to": group[-1]["updated_at"],
            "runs": len(group),
            "head_shas": len({r["head_sha"] for r in group}),
            "branches": len({r.get("head_branch") for r in group}),
            "cancelled_jobs": len(jobs),
            "cancelled_jobs_without_runner": sum(
                job_state(j) == "no_runner" for j in jobs),
            "median_age_min": round(median(
                [seconds(r["created_at"], r["updated_at"])
                 for r in group]) / 60, 1),
        })
    return out


def slowest_steps(runs, limit=12):
    """Longest steps of successful jobs, by median duration."""
    data = collections.defaultdict(list)
    for run in runs:
        for job in unique_jobs(run):
            if job_state(job) != "ran" or job.get("conclusion") != "success":
                continue
            for step in job.get("steps") or []:
                spent = seconds(step.get("started_at"),
                                step.get("completed_at"))
                if spent is not None and step.get("conclusion") != "skipped":
                    data[(workflow_file(run), job_name(job["name"]),
                          step["name"].split("\n")[0][:60])].append(spent)
    rows = [{"workflow": k[0], "job": k[1], "step": k[2], **stats(v, 2)}
            for k, v in data.items()]
    rows.sort(key=lambda r: (-r["median_min"], r["workflow"], r["job"],
                             r["step"]))
    return rows[:limit]


def peak_concurrency(runs):
    """Most jobs observed running at once: a lower bound, the data is a sample."""
    events = []
    for run in runs:
        for job in unique_jobs(run):
            if (job_state(job) == "ran" and job.get("started_at")
                    and job.get("completed_at")):
                mac = job_os(job).startswith("macos")
                events.append((job["started_at"], 1, mac))
                events.append((job["completed_at"], -1, mac))
    total = macos = peak = peak_macos = 0
    for _, delta, mac in sorted(events):
        total += delta
        macos += delta * mac
        peak, peak_macos = max(peak, total), max(peak_macos, macos)
    return {"all": peak, "macos": peak_macos}


def superseded(runs, sample):
    """Obsolete revisions of the branches whose every run was fetched."""
    heads = collections.defaultdict(lambda: collections.defaultdict(list))
    for run in runs:
        sha, event = run["head_sha"], run["event"]
        if str(sample.get(f"{sha}:{event}", "")).startswith("branch:"):
            heads[(run.get("head_branch"), event)][sha].append(run)
    out = []
    for (branch, event), revisions in sorted(heads.items()):
        sets = list(revisions.values())
        sets.sort(key=lambda m: min(r["created_at"] for r in m))
        stale = 0
        for current, newer in itertools.pairwise(sets):
            next_push = min(r["created_at"] for r in newer)
            stale += max(r["updated_at"] for r in current) > next_push
        out.append({"branch": branch, "event": event, "revisions": len(sets),
                    "runs": sum(len(m) for m in sets),
                    "still_live_when_replaced": stale})
    return out


def classify_annotation(message):
    text = message.lower()
    if "higher priority waiting request" in text:
        return "concurrency group"
    if "canceled by" in text or "cancelled by" in text:
        return "cancel request by a user or token"
    if "not acquired by runner" in text:
        return "runner never acquired"
    if "exceeded the maximum execution time" in text:
        return "job timeout"
    return None


def load_annotations(path):
    counts = collections.Counter()
    if path.exists():
        for line in path.read_text().splitlines():
            if not line:
                continue
            found = {classify_annotation(m)
                     for m in json.loads(line)["messages"]} - {None}
            for kind in found or {"other or none"}:
                counts[kind] += 1
    return dict(counts.most_common())


def analyze(data_dir, workflow_inventory=None):
    data_dir = Path(data_dir)
    runs = list(load_runs(data_dir / "runs.jsonl").values())
    sample_path = data_dir / "sample.json"
    sample = (json.loads(sample_path.read_text())
              if sample_path.exists() else {})
    sets = []
    inventory = workflow_inventory_index(workflow_inventory) if workflow_inventory is not None else None
    observed_keys = set()
    for key, members in group_sets(runs).items():
        sha, event, _, _ = key
        observed_keys.add(key)
        result = analyze_set(members)
        result["stratum"] = sample.get(f"{sha}:{event}", "unsampled")
        result["comparison_exclusions"] = comparison_exclusions(members, result)
        if inventory is not None:
            result["workflow_inventory"] = reconcile_workflows(members, inventory.get(key))
        sets.append(result)
    sets.sort(key=lambda s: (s["created_at"], s["head_sha"], s["event"]))

    # Push and schedule runs also run the `slow` tests: keep them out of the
    # per-job tables so they describe pull requests only.
    pr_runs = [r for r in runs if r["event"] == "pull_request"]
    groups = {}
    for event in sorted({s["event"] for s in sets}):
        for klass in sorted({s["class"] for s in sets if s["event"] == event}):
            groups[f"{event}/{klass}"] = aggregate(
                [s for s in sets
                 if s["event"] == event and s["class"] == klass])
    pr = [s for s in sets if s["event"] == "pull_request"]
    groups["pull_request/required_ok"] = aggregate(
        [s for s in pr if s["required_ok"]])
    groups["pull_request/required_ok_first_attempt"] = aggregate(
        [s for s in pr if s["required_ok"] and not s["rerun"]])
    # Green candidates were drawn evenly from successful CI Pipeline runs, so
    # this figure does not depend on the sizes chosen for the other strata.
    groups["pull_request/required_ok_green_candidates"] = aggregate(
        [s for s in pr
         if s["required_ok"] and s["stratum"] == "green-candidate"])
    groups["pull_request/observed_complete_first_attempt"] = aggregate(
        [s for s in pr if not s["comparison_exclusions"]])
    if inventory is not None:
        groups["pull_request/inventory_matched_first_attempt"] = aggregate(
            [s for s in pr if not s["comparison_exclusions"] and
             s["workflow_inventory"]["status"] == "matched"])
    report = {
        "required_checks": list(REQUIRED_CHECKS),
        "n_runs": len(runs),
        "n_sets": len(sets),
        "groups": groups,
        "config_timings": config_timings(pr_runs),
        "slowest_steps": slowest_steps(pr_runs),
        "peak_concurrency": peak_concurrency(runs),
        "superseded": superseded(runs, sample),
        "cancel_clusters": cancel_clusters(runs),
        "cancel_annotations": load_annotations(
            data_dir / "annotations.jsonl"),
        "sets": [{k: v for k, v in s.items()
                  if k not in ("queue_s", "compute_s_by_config")}
                 for s in sets],
    }
    if inventory is not None:
        report["workflow_inventory_sha256"] = hashlib.sha256(json.dumps(
            workflow_inventory, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        report["workflow_inventory_unobserved"] = [
            {"head_sha": k[0], "event": k[1], "head_branch": k[2], "pull_request_number": k[3] or None,
             "rules_revision": inventory[k][0], "workflows": sorted(inventory[k][1])}
            for k in sorted(inventory.keys() - observed_keys)]
    return report


def fmt(value):
    return "n/a" if value is None else str(value)


def stat_cells(entry):
    return (f"{entry['n']} | {fmt(entry['median_min'])} | "
            f"{fmt(entry['p95_min'])} | {fmt(entry['min_min'])} | "
            f"{fmt(entry['max_min'])}")


def to_markdown(report):
    lines = ["# GitHub Actions telemetry", "",
             (f"{report['n_runs']} runs, {report['n_sets']} sets. Times are in "
             "minutes. p95 is given only when n >= 20."), "",
             ("For first-attempt comparisons, use the observed-complete cohort. "
              "It excludes failed, pending, rerun and unmeasured jobs. It cannot "
              "prove that every expected workflow was collected."), ""]
    if "workflow_inventory_unobserved" in report:
        lines += ["The inventory-matched cohort requires an explicit revision-bound "
                  "workflow inventory. Its completeness depends on the supplied rules.",
                  f"Inventory SHA-256: `{report['workflow_inventory_sha256']}`.",
                  f"Unobserved inventory sets: {len(report['workflow_inventory_unobserved'])}.", ""]
    for name, group in report["groups"].items():
        if not group["n_sets"]:
            if name in ("pull_request/observed_complete_first_attempt",
                        "pull_request/inventory_matched_first_attempt"):
                lines += [f"## {name}", "", "No comparable observations.", ""]
            continue
        jobs = group["runnable_jobs_per_set"]
        flows = group["workflows_per_set"]
        lines += [
            (f"## {name} (n={group['n_sets']}, {group['first_created'][:10]} "
            f"to {group['last_created'][:10]})"), "",
            (f"- workflows per set: median {flows['median']} "
            f"({flows['min']}-{flows['max']})"),
            (f"- runnable jobs per set: median {jobs['median']} "
            f"({jobs['min']}-{jobs['max']}); by OS (median) "
            f"{group['jobs_per_set_by_os']}"),
            (f"- runs cancelled: {group['cancelled_runs']}/"
            f"{group['total_runs']}; runnable jobs without runner: "
            f"{group['no_runner_jobs']}/{group['total_runnable_jobs']}"),
            (f"- jobs that compiled something, per set (median): "
            f"{group['compiling_jobs_per_set']}"),
            (f"- mean step minutes per measured set ({group['steps_measured_sets']}): "
             f"{group['steps_mean_min_per_set']}"),
            f"- last required check to finish: {group['last_required_check']}",
            "", "| metric | n | median | p95 | min | max |",
            "|---|---|---|---|---|---|",
            f"| runner-minutes per set | {stat_cells(group['compute'])} |",
        ]
        for os_name, entry in group["compute_by_os"].items():
            lines.append(f"| runner-minutes {os_name} | {stat_cells(entry)} |")
        for key, label in (
                ("queue_per_job", "queue per job"),
                ("time_to_required", "time to seven required checks"),
                ("last_required_queue", "last required check: queue"),
                ("last_required_exec", "last required check: execution"),
                ("duration", "set duration")):
            lines.append(f"| {label} | {stat_cells(group[key])} |")
        lines.append("")
    lines += ["## Successful pull-request jobs (median minutes)", "",
              ("| workflow :: job | n | exec | queue | install | configure | "
              "build | test | mixed |"), "|---|---|---|---|---|---|---|---|---|"]
    ordered = sorted(report["config_timings"].items(),
                     key=lambda kv: (-kv[1]["execution"]["median_min"], kv[0]))
    for key, entry in ordered:
        cells = " | ".join(fmt(entry[k]["median_min"]) for k in (
            "execution", "queue", "install", "configure", "build", "test",
            "mixed"))
        lines.append(f"| {key} | {entry['execution']['n']} | {cells} |")
    lines += ["", "## Slowest pull-request steps (successful jobs, minutes)", "",
              "| workflow :: job | step | n | median | p95 | max |",
              "|---|---|---|---|---|---|"]
    for r in report["slowest_steps"]:
        lines.append(f"| {r['workflow']} :: {r['job']} | {r['step']} | {r['n']} "
                     f"| {r['median_min']} | {fmt(r['p95_min'])} | "
                     f"{r['max_min']} |")
    peak = report["peak_concurrency"]
    lines += ["", (f"Peak jobs observed running at once: {peak['all']}, of which "
              f"macOS: {peak['macos']}."), "", "## Superseded revisions", ""]
    lines += [f"- `{r['branch']}` ({r['event']}): {r['revisions']} revisions, "
              f"{r['runs']} runs, {r['still_live_when_replaced']} still live "
              "when the next one was pushed" for r in report["superseded"]]
    lines += ["", "## Cancellation clusters (runs ended within 120 s)", "",
              ("| from | to | runs | SHAs | cancelled jobs | without runner | "
              "median run age (min) |"), "|---|---|---|---|---|---|---|"]
    for c in report["cancel_clusters"]:
        if c["runs"] < 10:
            continue
        lines.append(
            f"| {c['from']} | {c['to']} | {c['runs']} | {c['head_shas']} | "
            f"{c['cancelled_jobs']} | {c['cancelled_jobs_without_runner']} | "
            f"{c['median_age_min']} |")
    lines += ["", "## Cancellation annotations (sampled jobs)", ""]
    lines += [f"- {kind}: {count}"
              for kind, count in report["cancel_annotations"].items()]
    return "\n".join(lines) + "\n"


def build_parser():
    parser = argparse.ArgumentParser(
        description=(__doc__ or "").split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("fetch", help="download runs and jobs with gh")
    f.add_argument("--repo", required=True)
    f.add_argument("--out", required=True)
    f.add_argument("--since", help="YYYY-MM-DD, needed for sampled strata")
    f.add_argument("--until", help="YYYY-MM-DD")
    for name in ("green", "cancelled", "failed", "push", "schedule"):
        f.add_argument(f"--{name}", type=int, default=0, metavar="N")
    f.add_argument("--branch", action="append", default=[],
                   help="fetch every run of this branch (repeatable)")
    f.add_argument("--annotations", type=int, default=0, metavar="N",
                   help="annotations of N cancelled jobs per set")
    f.add_argument("--max-calls", type=int, default=2000)
    a = sub.add_parser("analyze", help="offline analysis")
    a.add_argument("--data", required=True)
    a.add_argument("--json")
    a.add_argument("--markdown")
    a.add_argument("--workflow-inventory", help="revision-bound expected workflow inventory JSON")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "fetch":
        sampled = (args.green or args.cancelled or args.failed or args.push
                   or args.schedule)
        if sampled and not (args.since and args.until):
            parser.error("--since and --until are required when sampling")
        if bool(args.since) != bool(args.until):
            parser.error("--since and --until go together")
        fetch(args)
        return 0
    try:
        inventory = json.loads(Path(args.workflow_inventory).read_text()) if args.workflow_inventory else None
        report = analyze(args.data, inventory)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if args.json:
        Path(args.json).write_text(
            json.dumps(report, indent=1, sort_keys=True) + "\n")
    text = to_markdown(report)
    if args.markdown:
        Path(args.markdown).write_text(text)
    if not (args.json or args.markdown):
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
