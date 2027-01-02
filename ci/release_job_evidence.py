"""Collect and verify executed release jobs for one exact commit, using gh."""
import argparse
import json
import re
import shutil
import subprocess  # nosec B404
from datetime import datetime, timezone
from pathlib import Path

# These are release evidence requirements, including the seven required checks.
REQUIRED = {
    "ci.yml": ("Release Build & Tests", "Native Tests (ubuntu-24.04-arm)"),
    "cmake.yml": ("Linux GCC", "Linux Clang", "Windows MSVC", "Windows MinGW"),
    "infra-sanitizers.yml": ("ASan + UBSan (full suite)",),
    "install-test.yml": ("install-test (ubuntu-latest)", "install-test (macos-26-intel)",
                         "install-test-openmp"),
    "macos-arm64.yml": ("CMake Release (arm64)", "Native Tests (arm64)", "Wheel (arm64)"),
}
WORKFLOW_NAMES = {"ci.yml": "CI Pipeline", "cmake.yml": "CMake Build",
                  "infra-sanitizers.yml": "Sanitizers, Valgrind & Static Analysis",
                  "install-test.yml": "Install Test (Matrix)", "macos-arm64.yml": "macOS arm64"}
RUN_FIELDS = ("id", "name", "head_sha", "run_attempt", "event", "created_at", "status",
              "conclusion", "html_url")
JOB_FIELDS = ("id", "name", "run_id", "run_attempt", "head_sha", "runner_id", "status",
              "conclusion", "started_at", "completed_at")
STEPS = {
    "Release Build & Tests": ("Build", "Run Core Regression Tests", "Run Full Test Suite"),
    "Native Tests (ubuntu-24.04-arm)": ("Build native test build", "Run native test suite"),
    "ASan + UBSan (full suite)": ("Build", "Full test suite under sanitizers"),
    "CMake Release (arm64)": ("Build", "Test"),
    "Native Tests (arm64)": ("Build native test build", "Run native test suite"),
    "Wheel (arm64)": ("Build wheel via cibuildwheel",),
    "install-test-openmp": ("Verify OpenMP was actually enabled", "Run consumer"),
}
for _name in REQUIRED["cmake.yml"]:
    STEPS[_name] = ("Build", "Test")
for _name in REQUIRED["install-test.yml"][:2]:
    STEPS[_name] = ("Check the installed artifacts are shared libraries", "Run consumer")


def api(repo, path):
    if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*/[A-Za-z0-9_-][A-Za-z0-9_.-]*", repo):
        raise ValueError("invalid repository")
    workflow = "|".join(re.escape(name) for name in REQUIRED)
    allowed = (rf"actions/workflows/(?:{workflow})/runs\?head_sha=[0-9a-f]{{40}}"
               r"|actions/runs/[0-9]+/attempts/[0-9]+/jobs\?unused=1")
    if not re.fullmatch(rf"(?:{allowed})&per_page=100&page=[1-9][0-9]*", path):
        raise ValueError("invalid release evidence endpoint")
    executable = shutil.which("gh")
    if not executable:
        raise RuntimeError("gh is required to collect release evidence")
    # The executable is resolved locally and the endpoint is restricted above. No shell is used.
    proc = subprocess.run(["gh", "api", f"repos/{repo}/{path}"],  # nosec B603  # nosemgrep
                          executable=str(Path(executable).resolve()), capture_output=True, text=True, check=True)
    return json.loads(proc.stdout)


def pages(repo, path, key):
    rows = []
    for page in range(1, 101):
        data = api(repo, f"{path}&per_page=100&page={page}")
        rows.extend(data[key])
        if len(rows) == data["total_count"]:
            return rows
        if not data[key] or len(rows) > data["total_count"]:
            break
    raise ValueError(f"incomplete listing for {path}")


def collect(repo, revision):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError("invalid repository")
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("full commit SHA required")
    workflows = {}
    for filename in REQUIRED:
        runs = pages(repo, f"actions/workflows/{filename}/runs?head_sha={revision}", "workflow_runs")
        runs = [r for r in runs if r["event"] in ("push", "workflow_dispatch")]
        if not runs:
            workflows[filename] = {"runs": [], "jobs": []}
            continue
        runs.sort(key=lambda r: (r["created_at"], r["id"]))
        latest = runs[-1]
        jobs = pages(repo, f"actions/runs/{latest['id']}/attempts/{latest['run_attempt']}/jobs?unused=1", "jobs")
        compact = []
        for job in jobs:
            row = {k: job.get(k) for k in JOB_FIELDS}
            row["successful_steps"] = sorted(s["name"] for s in job.get("steps") or []
                                             if s.get("conclusion") == "success" and s.get("name") in STEPS.get(job["name"], ()))
            compact.append(row)
        workflows[filename] = {"runs": [{k: r.get(k) for k in RUN_FIELDS} for r in runs],
                               "jobs": compact}
    return {"revision": revision, "repository": repo,
            "observed_at": datetime.now(timezone.utc).isoformat(), "workflows": workflows}


def verify(evidence):
    revision = evidence["revision"]
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("full commit SHA required")
    gates = {}
    for filename, required in REQUIRED.items():
        item = evidence["workflows"].get(filename, {})
        runs = item.get("runs", [])
        if any(r["head_sha"] != revision or r["event"] not in ("push", "workflow_dispatch")
               or r["name"] != WORKFLOW_NAMES[filename] for r in runs):
            raise ValueError("mixed revision, workflow or unsupported event")
        if not runs:
            gates[filename] = {"verdict": "missing"}
            continue
        runs = sorted(runs, key=lambda r: (r["created_at"], r["id"]))
        if len(runs) > 1 and runs[-2]["created_at"] == runs[-1]["created_at"]:
            gates[filename] = {"verdict": "ambiguous"}
            continue
        run = runs[-1]
        jobs = item.get("jobs", [])
        if any(j["run_id"] != run["id"] or j["run_attempt"] != run["run_attempt"]
               or j["head_sha"] != revision for j in jobs):
            raise ValueError("jobs do not match selected run attempt")
        results = {}
        for name in required:
            matches = [j for j in jobs if j["name"] == name]
            if len(matches) != 1:
                results[name] = "missing" if not matches else "ambiguous"
                continue
            job = matches[0]
            try:
                start = datetime.fromisoformat(job["started_at"].replace("Z", "+00:00"))
                end = datetime.fromisoformat(job["completed_at"].replace("Z", "+00:00"))
                timed = start.tzinfo is not None and end.tzinfo is not None and start <= end
            except (AttributeError, TypeError, ValueError):
                timed = False
            results[name] = ("passed" if job["status"] == "completed" and job["conclusion"] == "success"
                             and isinstance(job["runner_id"], int) and job["runner_id"] > 0 and timed
                             and set(STEPS[name]).issubset(job["successful_steps"]) else "not_passed")
        passed = run["status"] == "completed" and run["conclusion"] == "success" and all(
            value == "passed" for value in results.values())
        gates[filename] = {"verdict": "passed" if passed else "not_passed", "run_id": run["id"],
                           "attempt": run["run_attempt"], "jobs": results}
    return {"revision": revision, "gates": gates,
            "passed": all(g["verdict"] == "passed" for g in gates.values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--repo")
    source.add_argument("--replay", type=Path)
    parser.add_argument("--revision")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.replay:
        evidence = json.loads(args.replay.read_text())
        result = verify(evidence)
        if result != evidence.get("verification"):
            raise ValueError("recorded verification differs from replay")
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if result["passed"] else 2
    if not args.revision or not args.output:
        parser.error("--repo requires --revision and --output")
    evidence = collect(args.repo, args.revision)
    evidence["verification"] = verify(evidence)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(evidence, output, indent=2, sort_keys=True)
        output.write("\n")
    return 0 if evidence["verification"]["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
