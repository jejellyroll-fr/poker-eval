"""Tests of scripts/ci/change_impact.py and .github/ci/change-impact.yml.

The golden table below is written by hand: it must never be derived from the
configuration it checks. Mutation tests then damage the configuration and the
script, and require the checks to notice.

Run: python3 -m unittest discover -s scripts/ci/tests -p 'test_change_impact.py'
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "ci" / "change_impact.py"
CONFIG = ROOT / ".github" / "ci" / "change-impact.yml"
WORKFLOWS = ROOT / ".github" / "workflows"

sys.path.insert(0, str(SCRIPT.parent))
import change_impact as ci  # noqa: E402

# --------------------------------------------------------------------------
# Job names, as GitHub shows them
# --------------------------------------------------------------------------
RELEASE, CROSS = "Release Build & Tests", "Cross-Module Test Targets"
EXPERIMENTAL = "Experimental API Build & Tests"
NATIVE_ARM = "Native Tests (ubuntu-24.04-arm)"
NATIVE_MAC = "Native Tests (macos-26-intel)"
PORTABLE, PARITY = "Portable Build & SIMD Dispatch", "Backend Parity Matrix"
OPENCL = "OpenCL Solver Parity (PoCL)"
GCC, CLANG, MACOS = "Linux GCC", "Linux Clang", "macOS Clang (Intel)"
MSVC, MINGW = "Windows MSVC", "Windows MinGW"
ASAN = "ASan + UBSan (full suite)"
VALGRIND = "Valgrind (CFR solve, leak threshold)"
CPPCHECK = "cppcheck (non-blocking)"
EX_L, EX_M = "examples-build (ubuntu-latest)", "examples-build (macos-26-intel)"
GPU_L, GPU_M = "gpu-build (ubuntu-latest)", "gpu-build (macos-26-intel)"
CUDA = "cuda-build"
GUI_L, GUI_M = "gui-build (ubuntu-latest)", "gui-build (macos-26-intel)"
GUI_W = "gui-build (windows-2022)"
INST = {"install-test (ubuntu-latest)", "install-test (macos-26-intel)",
        "install-test-openmp", "install-test-static (ubuntu-latest)",
        "install-test-static (macos-26-intel)"}
WHEELS = {"Wheel (ubuntu-latest)", "Wheel (macos-26-intel)"}
FREEBSD, INVENTORY = "Build (FreeBSD x86_64)", "inventory"
STALL = "Script verdicts"
METAL = "Metal parity (arm64)"
INSTALLED_WHEEL = "installed-wheel"
RELEASE_CANDIDATE = "Linux x86_64 release candidate evidence"
MAC_RELEASE = {"macOS release candidate evidence (macos-15)",
               "macOS release candidate evidence (macos-15-intel)"}
OMAHA = "PLO6 n=2000 fingerprint and time envelope"
SBOM, SEQ = "research image SBOM", "Kuhn mutations and AKQ exact value"
SMOKE = "Cross-variant deterministic smoke"
ORACLE = "Detect solver oracle mutations"
A_REL, A_NAT, A_WHEEL = "CMake Release (arm64)", "Native Tests (arm64)", "Wheel (arm64)"
WEEKLY_SAN, WEEKLY_BENCH = "Debug + Sanitizers (Weekly)", "Performance Benchmarks"
QUARANTINE = "Debug + Sanitizers (Quarantined Tests)"

REQUIRED = {GCC, CLANG, MSVC, MINGW, NATIVE_ARM, RELEASE, ASAN}
# Jobs that run the whole ctest suite.
FULL_SUITE = {RELEASE, EXPERIMENTAL, NATIVE_ARM, NATIVE_MAC, GCC, CLANG, MACOS,
              MSVC, MINGW, ASAN, A_REL, A_NAT}
# Jobs that compile test sources but run only some cases.
PARTIAL_TESTS = {CROSS, PORTABLE, PARITY, OPENCL, VALGRIND, GUI_W}
GPU_SET = {GCC, CLANG, MACOS, MSVC, MINGW, PARITY, OPENCL, CPPCHECK, GPU_L, GPU_M, CUDA,
           GUI_W, A_REL, "Build (FreeBSD x86_64)"}
EXAMPLES_SET = {RELEASE, GCC, CLANG, MACOS, MSVC, MINGW, VALGRIND, CPPCHECK,
                EX_L, EX_M, A_REL,
                "install-test (ubuntu-latest)", "install-test (macos-26-intel)"}
# examples-build.yml is being folded into install-test; accept both trees.
GONE = set() if (WORKFLOWS / "examples-build.yml").exists() else {EX_L, EX_M}
# Added by the compiler-cache change; a full plan has to keep both legs.
CACHE = ({"ccache gcc", "ccache clang"}
         if (WORKFLOWS / "ccache-measure.yml").exists() else set())
PACKAGED = INST | WHEELS | {FREEBSD, A_WHEEL}
NATIVE = (FULL_SUITE | PARTIAL_TESTS | GPU_SET | EXAMPLES_SET | PACKAGED
          | {GUI_L, GUI_M})

# A referrer tree that does not depend on the repository contents.
CORPUS = {
    "tests/test_reader.py":
        'PROFILE = "benchmarks/profiles/issue-285-gpu-gate/metal-cfr.json"\n'
        'DOC = ROOT / "docs" / "used.md"\nfrom research.pkg.mod import run\n'
        "# see docs/comment.md\n"
        "# rebuilt from benchmarks/baseline/c.json\n"
        'BASELINE = "benchmarks/baseline/c.json"\n'
        'EQUITY = "benchmarks/equity/fixture.json"\n',
    "tests/CMakeLists.txt": "add_test(x ${CMAKE_SOURCE_DIR}/docs/fixture.md)\n",
    ".github/workflows/sequence-form.yml": "      run: cat docs/seq.md examples/nlhe_hu/b.json\n",
    "scripts/ci/reader.py": 'open("docs/infra.md")\n',
    "tests/macro.c": '#define DOC "docs/macro.md"\n',
    "scripts/benchmarks/reader.py": 'open("docs/bench.md")\n',
    "benchmarks/solver/probe.py": 'open("docs/chain/data.json")\n',
    "docs/chain/data.json": '{"evidence": "docs/chain/evidence.md"}\n',
}


def corpus(_rev):
    return CORPUS


# path -> (jobs selected because of this path, domains, full validation)
# For a full plan the job set lists the impacted jobs only.
GOLDEN = {
    "src/core/a.c": (NATIVE | {OMAHA, SMOKE},
                     {"shared-components", "evaluator-equity"}, False),
    "include/poker_eval/solver/pe_solver.h":
        (NATIVE | {OMAHA, SMOKE}, {"shared-headers", "cfr-solvers"}, False),
    "src/solver/domain/plo4_river_tree.c":
        (NATIVE | {OMAHA, SMOKE, ORACLE},
         {"shared-components", "cfr-solvers", "plo4-5-6"}, False),
    "src/gpu/kernel.cu": (GPU_SET, {"gpu-backend"}, False),
    "src/gpu/opencl/kernel.cl":
        (GPU_SET | FULL_SUITE | PARTIAL_TESTS, {"gpu-backend"}, False),
    "include/poker_eval/gpu/a.h": (NATIVE, {"shared-headers", "gpu-backend"}, False),
    "src/examples/a.c": (EXAMPLES_SET, {"shared-components"}, False),
    "src/benchmarks/a.c": (EXAMPLES_SET, {"shared-components"}, False),
    "CMakeLists.txt": (NATIVE | {OMAHA, SMOKE}, {"shared-components"}, False),
    "tools/pe_a.c": (NATIVE, {"shared-components"}, False),
    "tools/poker_eval_trainer_gui.c": ({GUI_L, GUI_M, GUI_W}, {"gui"}, False),
    "tools/poker_eval_studio.c": (set(), {"gui"}, True),
    "tests/test_a.c": (FULL_SUITE | PARTIAL_TESTS, {"tests"}, False),
    "tests/unity": (FULL_SUITE | PARTIAL_TESTS, {"tests"}, False),
    "tests/test_a.py": (FULL_SUITE, {"tests"}, False),
    "tests/test_python_rng_seed.py":
        (FULL_SUITE | WHEELS | {A_WHEEL},
         {"tests", "python-bindings", "packaging"}, False),
    "tests/fixtures/wave1-ranking-v1.json":
        (FULL_SUITE | PARTIAL_TESTS | WHEELS | {A_WHEEL},
         {"tests", "python-bindings", "packaging"}, False),
    "tests/notes.md": (set(), {"documentation"}, False),
    "bindings/python/pypokereval.c":
        ({GCC, CLANG, MACOS, MSVC, FREEBSD, A_REL, A_WHEEL} | WHEELS,
         {"python-bindings"}, False),
    "bindings/c/poker_eval_api.c":
        ({CROSS, GCC, CLANG, MACOS, MSVC, FREEBSD, A_REL}, {"c-api"}, False),
    # **/CMakeLists.txt is in two existing path filters.
    "bindings/CMakeLists.txt": (NATIVE | {OMAHA, SMOKE}, {"shared-components"}, False),
    "bindings/java/org/A.java": (set(), {"packaging"}, True),
    "bindings/python/README.md": (set(), {"documentation"}, False),
    "pyproject.toml": (WHEELS | {A_WHEEL}, {"packaging", "python-bindings"}, False),
    "vcpkg.json": (set(), {"packaging"}, True),
    "LICENSE": (PACKAGED, {"licences", "packaging"}, False),
    "README.md": (PACKAGED, {"licences", "packaging"}, False),
    "THIRD_PARTY_NOTICES.md": (PACKAGED, {"licences", "packaging"}, False),
    "docs/governance/licensing.md": (PACKAGED, {"licences", "packaging"}, False),
    "docs/governance/provenance.json": (set(), {"licences"}, False),
    "benchmarks/solver/a.py": (FULL_SUITE | {SMOKE}, {"benchmarks"}, False),
    "benchmarks/solver/a.c":
        (FULL_SUITE | PARTIAL_TESTS | {SMOKE}, {"benchmarks"}, False),
    "benchmarks/baseline/a.json": ({RELEASE}, {"benchmarks"}, False),
    "benchmarks/baseline/c.json": (FULL_SUITE, {"benchmarks"}, False),
    "benchmarks/profiles/issue-285-gpu-gate/metal-cfr.json":
        (FULL_SUITE, {"benchmarks"}, False),
    "benchmarks/other/a.c": (PARTIAL_TESTS, set(), False),
    "benchmarks/equity/fixture.json": (FULL_SUITE | {METAL}, {"benchmarks"}, False),
    "docs/infra.md": (set(), {"documentation"}, True),
    "docs/macro.md": (FULL_SUITE, {"documentation"}, False),
    "scripts/benchmarks/a.py": ({SMOKE}, {"benchmarks"}, False),
    "scripts/research/generate_stud_draw_a.py": (FULL_SUITE, {"tests"}, False),
    "scripts/run_gpu_multigame_validation.sh":
        (FULL_SUITE | GPU_SET, {"gpu-backend"}, False),
    "scripts/research/test_solver_oracle_mutations.py":
        ({ORACLE}, {"cfr-solvers", "tests"}, False),
    "scripts/check_arm64_vm_stalls.py": ({STALL}, {"ci-infrastructure"}, False),
    "docs/guide.md": (set(), {"documentation"}, False),
    "docs/comment.md": (set(), {"documentation"}, False),
    "docs/used.md": (FULL_SUITE, {"documentation"}, False),
    "docs/fixture.md": (FULL_SUITE, {"documentation"}, False),
    "docs/seq.md": ({SEQ}, {"documentation"}, False),
    "docs/bench.md": (set(), {"documentation"}, False),
    "docs/chain/evidence.md": (FULL_SUITE, {"documentation"}, False),
    "docs/tool.py": (set(), set(), True),
    "docs/tool.c": (set(), set(), True),
    "docs/tool.sh": (set(), set(), True),
    "notebooks/a.ipynb": (set(), {"documentation"}, False),
    "research/newpkg/a.py": (set(), {"research-standalone"}, False),
    "research/pkg/mod.py": (FULL_SUITE, {"research-native-dependent"}, False),
    "research/pkg/sibling.json": (FULL_SUITE, {"research-native-dependent"}, False),
    "research/plo4_x/a.py": (set(), {"research-standalone", "plo4-5-6"}, False),
    "research/deep_cfr/Dockerfile":
        ({SBOM}, {"research-standalone", "licences"}, False),
    "research/sequence_form/a.py": ({SEQ}, {"research-standalone"}, False),
    "examples/nlhe_hu/a.json": (FULL_SUITE | {SMOKE}, {"shared-components"}, False),
    "examples/nlhe_hu/b.json":
        (FULL_SUITE | {SMOKE, SEQ}, {"shared-components"}, False),
    "blob.xyz": (set(), set(), True),
    "scripts/plot_a.py": (set(), set(), True),
    ".github/workflows/ci.yml": (set(), {"ci-infrastructure"}, True),
    ".github/ci/change-impact.yml": (set(), {"ci-infrastructure"}, True),
    "ci/licensing_inventory.py": (set(), {"ci-infrastructure"}, True),
    "scripts/ci/change_impact.py": (set(), {"ci-infrastructure"}, True),
}
# The Metal job reads native and CTest inputs on every PR. The two independent
# wheel workflows also have their own path filters, including tests and bindings.
for path in (
    "src/core/a.c", "include/poker_eval/solver/pe_solver.h",
    "src/solver/domain/plo4_river_tree.c", "src/gpu/kernel.cu",
    "src/gpu/opencl/kernel.cl", "include/poker_eval/gpu/a.h", "CMakeLists.txt",
    "tools/pe_a.c", "tests/test_a.c", "tests/unity", "tests/test_a.py",
    "tests/test_python_rng_seed.py", "tests/fixtures/wave1-ranking-v1.json",
    "bindings/CMakeLists.txt", "benchmarks/solver/a.py", "benchmarks/solver/a.c",
    "benchmarks/baseline/c.json", "benchmarks/profiles/issue-285-gpu-gate/metal-cfr.json",
    "docs/macro.md", "scripts/research/generate_stud_draw_a.py",
    "scripts/run_gpu_multigame_validation.sh", "docs/used.md", "docs/fixture.md",
    "docs/chain/evidence.md", "research/pkg/mod.py", "research/pkg/sibling.json",
    "examples/nlhe_hu/a.json", "examples/nlhe_hu/b.json",
):
    jobs, domains, full = GOLDEN[path]
    GOLDEN[path] = (jobs | {METAL}, domains, full)

for path in (
    "src/core/a.c", "include/poker_eval/solver/pe_solver.h",
    "src/solver/domain/plo4_river_tree.c", "src/gpu/kernel.cu",
    "src/gpu/opencl/kernel.cl", "include/poker_eval/gpu/a.h", "src/examples/a.c",
    "src/benchmarks/a.c", "CMakeLists.txt", "tests/test_a.c", "tests/unity",
    "tests/test_a.py", "tests/test_python_rng_seed.py", "tests/fixtures/wave1-ranking-v1.json",
    "tests/notes.md", "bindings/python/pypokereval.c", "bindings/c/poker_eval_api.c",
    "bindings/CMakeLists.txt", "bindings/java/org/A.java", "bindings/python/README.md",
    "pyproject.toml",
):
    jobs, domains, full = GOLDEN[path]
    GOLDEN[path] = (jobs | {INSTALLED_WHEEL}, domains, full)

# Schedule-only jobs are reported, never selected.
GOLDEN_SCHEDULE = {
    "src/core/a.c": {WEEKLY_SAN, WEEKLY_BENCH, QUARANTINE},
    "src/examples/a.c": {WEEKLY_SAN, WEEKLY_BENCH},
    "tests/test_a.py": {WEEKLY_SAN, QUARANTINE},
    "benchmarks/other/a.c": {QUARANTINE},
    "docs/guide.md": set(),
}
ARM = ("macos-arm64",)


def change_status(module, path, config, workflows, **kwargs):
    kwargs.setdefault("labels", ARM)
    return module.build_plan([module.Change(path, "M")], config, workflows,
                             corpus, ["head"], **kwargs)


# Jobs that read the path although their own path filter never starts them.
GOLDEN_UNSTARTED = {
    "include/poker_eval/solver/pe_solver.h": {ORACLE},
    "benchmarks/baseline/a.json": {SMOKE},
    "benchmarks/baseline/c.json": {SMOKE},
}


def golden_failures(module, config, workflows, first_only=False) -> list:
    failures = []
    for path, (jobs, domains, full) in GOLDEN.items():
        if first_only and failures:
            break  # a mutant is killed by one failure; the rest is only slow
        jobs = jobs - GONE
        plan = change_status(module, path, config, workflows)
        selected = {j["check"] for j in plan["required_jobs"]}
        impacted = {j["check"] for j in plan["required_jobs"] if j.get("impacted")}
        if plan["full_validation"] != full:
            failures.append(f"{path}: full={plan['full_validation']}")
        if impacted != jobs:
            failures.append(f"{path}: +{sorted(impacted - jobs)} -{sorted(jobs - impacted)}")
        if set(plan["impacted_domains"]) != domains:
            failures.append(f"{path}: domains={plan['impacted_domains']}")
        labelled = {A_REL, A_NAT, A_WHEEL}  # the plan is computed with the label
        if not full and selected != jobs | REQUIRED | {INVENTORY, METAL, RELEASE_CANDIDATE} | MAC_RELEASE | labelled:
            failures.append(f"{path}: selection differs from impact+required+unconditional")
        if full and not (NATIVE | {INVENTORY, OMAHA, SMOKE, ORACLE, SEQ, SBOM, STALL}
                         | CACHE) - GONE <= selected:
            failures.append(f"{path}: a full plan is missing jobs")
        unstarted = {name for name in (SMOKE, ORACLE)
                     if any(v.startswith(name) and "does not start it" in v
                            for v in plan["complementary_validations"])}
        if unstarted != GOLDEN_UNSTARTED.get(path, set()):
            failures.append(f"{path}: unstarted jobs {sorted(unstarted)}")
        if path in GOLDEN_SCHEDULE:
            weekly = {name for name in (WEEKLY_SAN, WEEKLY_BENCH, QUARANTINE)
                      if any(v.startswith(name)
                             for v in plan["complementary_validations"])}
            if weekly != GOLDEN_SCHEDULE[path]:
                failures.append(f"{path}: schedule jobs {sorted(weekly)}")
    return failures


# --------------------------------------------------------------------------
# Temporary repositories
# --------------------------------------------------------------------------
GIT_ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, env=GIT_ENV,
                          capture_output=True, text=True).stdout.strip()


def write(repo, path, text="x\n"):
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def commit(repo, message="c"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return git(repo, "rev-parse", "HEAD")


class Repos:
    """One repository holding every git scenario, plus a shallow clone of it."""

    def __init__(self, directory: Path):
        self.repo = repo = directory / "repo"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "master")
        shutil.copytree(WORKFLOWS, repo / ".github" / "workflows")
        write(repo, "src/core/a.c", "int a(void) { return 1; }\n" * 20)
        write(repo, "docs/guide.md")
        write(repo, "docs/used.md", "used\n")
        write(repo, "tests/reader.py", 'open("docs/used.md")\n')
        write(repo, "blob.lnk", "regular\n")
        self.base = commit(repo)

        def branch(name, start="master"):
            git(repo, "checkout", "-q", "-B", name, start)

        branch("docs-only")
        write(repo, "docs/guide.md", "changed\n")
        write(repo, "docs/with space é.md")
        self.docs = commit(repo)
        branch("used-doc")
        write(repo, "docs/used.md", "changed\n")
        self.used = commit(repo)
        branch("rename")
        git(repo, "mv", "src/core/a.c", "docs/a.md")
        self.rename = commit(repo)
        branch("delete")
        git(repo, "rm", "-q", "docs/used.md")
        self.delete = commit(repo)
        branch("gitlink")
        git(repo, "update-index", "--add", "--cacheinfo", f"160000,{self.base},tests/unity")
        git(repo, "commit", "-q", "-m", "gitlink")
        self.gitlink = git(repo, "rev-parse", "HEAD")
        git(repo, "rm", "-q", "--cached", "tests/unity")
        git(repo, "checkout", "-q", "-f", "master")
        branch("typechange")
        (repo / "docs/guide.md").unlink()
        os.symlink("used.md", repo / "docs/guide.md")
        self.typechange = commit(repo)
        branch("stacked", "docs-only")
        write(repo, "docs/child.md")
        self.child = commit(repo)
        branch("stacked-code", "used-doc")
        write(repo, "docs/child.md")
        self.child_of_used = commit(repo)

        # Two merge bases: two branches that merged each other.
        branch("left")
        write(repo, "docs/left.md")
        left = commit(repo)
        branch("right")
        write(repo, "docs/right.md")
        right = commit(repo)
        branch("cross-a", left)
        git(repo, "merge", "-q", "--no-ff", "-m", "m", right)
        self.cross_a = git(repo, "rev-parse", "HEAD")
        branch("cross-b", right)
        git(repo, "merge", "-q", "--no-ff", "-m", "m", left)
        self.cross_b = git(repo, "rev-parse", "HEAD")

        git(repo, "checkout", "-q", "--orphan", "unrelated")
        self.unrelated = commit(repo)

        git(repo, "checkout", "-q", "-f", "master")
        write(repo, "src/core/a.c", "int a(void) { return 2; }\n")
        self.advanced = commit(repo, "master moves")
        self.shallow = directory / "shallow"
        subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{repo}",
                        str(self.shallow)], check=True, env=GIT_ENV, capture_output=True)


def git_failures(module, repos, first_only=False) -> list:
    failures = []

    def plan(base, head, root=None, **kwargs):
        root = root or repos.repo
        return module.plan_revisions(root, CONFIG, base, head, **kwargs)

    def impacted(result):
        return {j["check"] for j in result["required_jobs"] if j.get("impacted")}

    def expect(name, condition):
        if not condition:
            failures.append(name)

    def scenario(name, check):
        if first_only and failures:
            return  # a mutant is killed by one failure; the rest is only slow
        try:
            expect(name, check())
        except Exception as error:  # a crash is a failure of the scenario
            failures.append(f"{name}: {type(error).__name__}: {error}")

    def full(result, needle):
        return result["full_validation"] and any(
            needle in r for r in result["full_validation_reasons"])

    base = repos.base
    scenario("docs only", lambda: (lambda p: not p["full_validation"] and not impacted(p)
                                   and {j["check"] for j in p["required_jobs"]}
                                   == REQUIRED | {INVENTORY, METAL, RELEASE_CANDIDATE} | MAC_RELEASE)(plan(base, repos.docs)))
    scenario("fixture doc", lambda: GCC in impacted(plan(base, repos.used))
             and INST.isdisjoint(impacted(plan(base, repos.used))))
    scenario("deleted fixture", lambda: GCC in impacted(plan(base, repos.delete)))

    def renamed():
        result = plan(base, repos.rename)
        paths = {c["path"]: c for c in result["changed_paths"]}
        return (paths["src/core/a.c"]["status"] == "D"
                and paths["src/core/a.c"]["renamed_to"] == "docs/a.md"
                and paths["docs/a.md"]["renamed_from"] == "src/core/a.c"
                and "install-test (macos-26-intel)" in impacted(result))

    scenario("rename out of the library", renamed)
    scenario("submodule pointer", lambda: PORTABLE in impacted(plan(base, repos.gitlink)))
    scenario("type change", lambda: plan(base, repos.typechange)["changed_paths"][0]
             ["status"] == "T")
    scenario("shallow clone", lambda: full(
        plan("HEAD", "HEAD", root=repos.shallow), "shallow"))
    scenario("zero sha", lambda: full(plan("0" * 40, repos.docs), "no usable commit"))
    scenario("unknown sha", lambda: full(plan("f" * 40, repos.docs), "rev-parse"))
    scenario("no base", lambda: full(plan("", repos.docs), "no usable commit"))
    scenario("two merge bases", lambda: full(
        plan(repos.cross_a, repos.cross_b), "found 2"))
    scenario("no merge base", lambda: full(plan(repos.unrelated, repos.docs), "found 0"))
    scenario("empty diff", lambda: full(plan(base, base), "empty"))
    scenario("fork", lambda: full(plan(base, repos.docs, fork=True), "fork"))

    def moved():
        result = plan(repos.advanced, repos.docs)
        return (not result["full_validation"] and not impacted(result)
                and result["context"]["commits_behind_base"] == 1
                and any("after the merge base" in n for n in result["notes"]))

    scenario("base branch moved", moved)

    def stacked():
        result = plan(repos.docs, repos.child, base_ref="docs-only", default_ref="master")
        views = result["stacked_views"]
        return (full(result, "no proven validation")
                and views["incremental"]["changed_path_count"] == 1
                and views["cumulative"]["changed_path_count"] == 3)

    scenario("stacked on unvalidated parent", stacked)
    scenario("stacked on validated parent", lambda: not plan(
        repos.docs, repos.child, base_ref="docs-only", default_ref="master",
        parent_validated=repos.docs)["full_validation"])
    scenario("stale parent validation", lambda: plan(
        repos.used, repos.child_of_used, base_ref="used-doc", default_ref="master",
        parent_validated=repos.docs)["full_validation"])

    def cli(*args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = module.main(["--root", str(repos.repo), *args])
        return code, json.loads(out.getvalue())

    def missing_config():
        code, result = cli("--config", "/nonexistent", "--base", base, "--head", repos.docs)
        return (code == 0 and result["full_validation"]
                and {j["check"] for j in result["required_jobs"]} == REQUIRED)

    scenario("unreadable configuration", missing_config)

    def forked_cli():
        code, result = cli("--config", str(CONFIG), "--base", base, "--head", repos.docs,
                           "--base-repo", "o/r", "--head-repo", "someone/r")
        return code == 0 and result["full_validation"]

    scenario("fork from the command line", forked_cli)
    scenario("same repository from the command line", lambda: not cli(
        "--config", str(CONFIG), "--base", base, "--head", repos.docs,
        "--base-repo", "o/r", "--head-repo", "o/r")[1]["full_validation"])
    return failures


def safety_failures(module, config, workflows) -> list:
    """Properties that must hold whatever the configuration says."""
    failures = []

    def expect(name, condition):
        if not condition:
            failures.append(name)

    hostile = copy.deepcopy(config)
    for job in hostile["jobs"]:
        job.pop("consumes", None)
        job["when"] = "label"
    hostile["rules"].append({"match": ["**"], "covers": True})
    plan = change_status(module, "docs/guide.md", hostile, workflows, labels=())
    expect("required checks survive a hostile configuration",
           REQUIRED <= {j["check"] for j in plan["required_jobs"]})
    plan = change_status(module, ".github/workflows/ci.yml", hostile, workflows)
    expect("CI infrastructure stays full", plan["full_validation"])

    dropped = copy.deepcopy(config)
    dropped["jobs"] = [j for j in dropped["jobs"] if j["check"] not in REQUIRED]
    plan = change_status(module, "docs/guide.md", dropped, workflows)
    expect("a required check missing from the catalogue is still listed",
           REQUIRED <= {j["check"] for j in plan["required_jobs"]})

    renamed = dict(workflows)
    renamed["new.yml"] = module.Workflow("new.yml", True, [], [], ["brand-new"])
    plan = change_status(module, "docs/guide.md", config, renamed)
    expect("an uncatalogued job is always selected",
           "brand-new" in {j["check"] for j in plan["required_jobs"]})

    plan = module.build_plan([module.Change("docs/guide.md", "X")], config, workflows,
                             corpus, ["head"])
    expect("unknown change status is full", plan["full_validation"])
    plan = module.build_plan([module.Change("docs/guide.md", "M")], config, workflows)
    expect("no repository to search is full", plan["full_validation"])

    def broken(_rev):
        raise module.Uncertain("boom")

    plan = module.build_plan([module.Change("docs/guide.md", "M")], config, workflows,
                             broken, ["head"])
    expect("a failing reference search is full", plan["full_validation"])

    deep = {f"docs/cfr/d{i}.json": f"docs/cfr/d{i - 1}.json\n" for i in range(1, 20)}
    plan = module.build_plan([module.Change("docs/cfr/d0.json", "M")], config, workflows,
                             lambda _rev: deep, ["head"])
    expect("an unbounded reference chain is full", plan["full_validation"])
    plan = module.build_plan([], config, workflows, corpus, ["head"])
    expect("an empty change list is full", plan["full_validation"])
    return failures


# --------------------------------------------------------------------------
# Mutants
# --------------------------------------------------------------------------
def config_mutants(config):
    def mutant(label, edit):
        damaged = copy.deepcopy(config)
        edit(damaged)
        return label, damaged

    for i, rule in enumerate(config["rules"]):
        name = rule.get("name", rule["match"][0])
        yield mutant(f"drop rule {name}", lambda c, i=i: c["rules"].pop(i))
        for key in ("inputs", "domains", "exclude"):
            for item in rule.get(key, []):
                yield mutant(f"rule {name}: drop {key} {item}",
                             lambda c, i=i, k=key, v=item: c["rules"][i][k].remove(v))
        for key in ("references", "full", "covers"):
            if key in rule:
                yield mutant(f"rule {name}: drop {key}",
                             lambda c, i=i, k=key: c["rules"][i].pop(k))
    for i, job in enumerate(config["jobs"]):
        name = job["check"]
        if job.get("optional") and not (WORKFLOWS / job["workflow"]).exists():
            continue  # nothing to observe in a tree without the workflow
        yield mutant(f"drop job {name}", lambda c, i=i: c["jobs"].pop(i))
        for key in ("consumes", "extra_paths"):
            for item in job.get(key, []):
                yield mutant(f"job {name}: drop {key} {item}",
                             lambda c, i=i, k=key, v=item: c["jobs"][i][k].remove(v))
        for key in ("when", "label", "always"):
            if key in job:
                yield mutant(f"job {name}: drop {key}",
                             lambda c, i=i, k=key: c["jobs"][i].pop(k))


# Mutants that cannot change any plan, each with the reason.
EQUIVALENT = {
    # Without its `full` reason the rule no longer covers the path, and an
    # uncovered path is full anyway: the fail-safe makes these unobservable.
    "rule gui-nappgui: drop full",
    "rule package-managers: drop full",
    "rule uncovered-bindings: drop full",
    # An uncatalogued job is always selected, under its job id, which is the
    # check name of this one.
    "drop job inventory",
}

CODE_MUTANTS = [
    ('reasons.append("required status check of master, never removed")', "pass"),
    ('when = "pull_request" if required else entry.get("when", "pull_request")',
     'when = entry.get("when", "pull_request")'),
    ('INFRASTRUCTURE_PREFIXES = (".github/", "ci/", "scripts/ci/")',
     'INFRASTRUCTURE_PREFIXES = ("nothing/",)'),
    ('impact.full.append(f"{path}: no rule covers this path")', "pass"),
    ("if change.status not in KNOWN_STATUSES:", "if False:"),
    ("if git.is_shallow():", "if False:"),
    ('if not rev or rev == ZERO_SHA or rev.startswith("-"):', "if False:"),
    ("if len(found) != 1:", "if not found:"),
    ('"--no-renames", ', ""),
    ('"--ignore-submodules=none"', '"--ignore-submodules=all"'),
    ("if not changes and not uncertainties:", "if False:"),
    ("    if fork:\n", "    if False:\n"),
    ("        if not validated:\n", "        if False:\n"),
    ("parent_validated is not None and parent_validated == context.get(\"base\")",
     "parent_validated is not None"),
    ("if (name, job) not in catalogued:", "if False:"),
    ("        if check not in known_checks:\n", "        if False:\n"),
    ('            impact_reasons.append(f"{entry[\'workflow\']} reads: {_sample(read)}")',
     "            pass"),
    ('                impact_reasons.append(f"path filter of {workflow.name}: '
     '{_sample(matched)}")', "                pass"),
    ("        if not _is_comment(line):", "        if True:"),
    ("    if DIRECTIVE.match(line):", "    if False:"),
    ('        pending = [(target, regex) for target, regex in candidates',
     '        pending = [(target, regex) for target, regex in candidates[:0]'),
    ("        start = text.find(token, last)", "        start = -1"),
    ("            if effects[referrer][1] and new:", "            if False:"),
    ("            added[path].inputs |= effect.inputs", "            pass"),
    ("            added[path].workflows |= effect.workflows", "            pass"),
    ("            added[path].full.extend(", "            str("),
    ("                added[path].full.append(reason)", "                pass"),
    ("                impacts[path].full.append(\n", "                str(\n"),
    ("        uncertainties.append(str(error))\n    if not changes",
     "        pass\n    if not changes"),
    ("    except (Uncertain, ValueError) as error:\n        uncertainties.append(str(error))",
     "    except (Uncertain, ValueError) as error:\n        pass"),
    ("                impact.full.extend(extra.full)\n", ""),
    ("    full = bool(reasons)\n", "    full = bool(uncertainties)\n"),
    ("    except Exception as error:  # any failure means: validate everything",
     "    except KeyError as error:"),
    ("    fork = bool(args.base_repo) and args.head_repo != args.base_repo",
     "    fork = False"),
]


def mutated_module(old, new):
    source = SCRIPT.read_text(encoding="utf-8")
    if old not in source:
        return None
    module = types.ModuleType("change_impact_mutant")
    sys.modules[module.__name__] = module  # dataclasses look the module up
    exec(compile(source.replace(old, new, 1), str(SCRIPT), "exec"), module.__dict__)
    return module


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = ci.load_config(CONFIG)
        cls.workflows = ci.load_workflows(WORKFLOWS)


class GoldenTest(Base):
    def test_golden_table(self):
        self.assertEqual(golden_failures(ci, self.config, self.workflows), [])

    def test_safety_properties(self):
        self.assertEqual(safety_failures(ci, self.config, self.workflows), [])

    def test_mixed_change_is_the_union(self):
        plan = ci.build_plan(
            [ci.Change("docs/guide.md", "M"), ci.Change("tools/poker_eval_trainer_gui.c", "M"),
             ci.Change("bindings/c/a.c", "A")],
            self.config, self.workflows, corpus, ["head"])
        impacted = {j["check"] for j in plan["required_jobs"] if j["impacted"]}
        self.assertEqual(impacted, {GUI_L, GUI_M, GUI_W, CROSS, GCC, CLANG, MACOS, MSVC,
                                    FREEBSD, INSTALLED_WHEEL})
        self.assertFalse(plan["full_validation"])

    def test_one_unknown_file_makes_a_mixed_change_full(self):
        plan = ci.build_plan(
            [ci.Change("docs/guide.md", "M"), ci.Change("mystery", "A")],
            self.config, self.workflows, corpus, ["head"])
        self.assertTrue(plan["full_validation"])
        self.assertEqual(plan["skippable_jobs"], [])

    def test_arm64_is_advised_without_the_label(self):
        plan = change_status(ci, "src/core/a.c", self.config, self.workflows, labels=())
        self.assertNotIn(A_REL, {j["check"] for j in plan["required_jobs"]})
        self.assertTrue(any(A_REL in v for v in plan["complementary_validations"]))

    def test_every_job_has_a_reason(self):
        plan = change_status(ci, "docs/used.md", self.config, self.workflows)
        for job in plan["required_jobs"] + plan["skippable_jobs"]:
            self.assertTrue(job["reasons"], job["check"])


class GitTest(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.directory = tempfile.TemporaryDirectory()
        cls.repos = Repos(Path(cls.directory.name))

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def test_git_scenarios(self):
        self.assertEqual(git_failures(ci, self.repos), [])

    def test_output_and_summary_files(self):
        out = Path(self.directory.name) / "plan.json"
        summary = Path(self.directory.name) / "summary.md"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ci.main(
                ["--root", str(self.repos.repo), "--config", str(CONFIG),
                 "--base", self.repos.base, "--head", self.repos.docs,
                 "--output", str(out), "--summary", str(summary)]), 0)
        self.assertEqual(json.loads(out.read_text())["mode"], "shadow")
        self.assertIn("shadow mode", summary.read_text())

    def test_code_mutants_are_killed(self):
        survivors = []
        for old, new in CODE_MUTANTS:
            module = mutated_module(old, new)
            if module is None:
                survivors.append(f"mutant no longer applies: {old!r}")
                continue
            checks = (lambda: golden_failures(module, self.config, self.workflows, first_only=True),
                      lambda: safety_failures(module, self.config, self.workflows),
                      lambda: git_failures(module, self.repos, first_only=True))
            for check in checks:
                try:
                    if check():
                        break
                except Exception:
                    break
            else:
                survivors.append(f"survived: {old.strip()!r} -> {new.strip()!r}")
        self.assertEqual(survivors, [])


class ConfigMutationTest(Base):
    def test_config_mutants_are_killed(self):
        survivors, total = [], 0
        for label, damaged in config_mutants(self.config):
            total += 1
            if not golden_failures(ci, damaged, self.workflows, first_only=True):
                survivors.append(label)
        self.assertGreater(total, 100)
        self.assertEqual(sorted(set(survivors) - EQUIVALENT), [])


def job_legs(job_id, job):
    """[(check name, matrix values)] as GitHub would name them."""
    matrix = (job.get("strategy") or {}).get("matrix") or {}
    legs = matrix.get("include")
    if not legs:
        keys = [k for k in matrix if k != "include"]
        legs = [{keys[0]: v} for v in matrix[keys[0]]] if keys else [{}]
    result = []
    for leg in legs:
        name = job.get("name")
        if name is None:
            # GitHub lists every matrix value; the catalogue keeps the image.
            values = str(leg["os"]) if "os" in leg else ", ".join(map(str, leg.values()))
            name = f"{job_id} ({values})" if leg else job_id
        name = re.sub(r"\$\{\{\s*matrix\.(\w+)\s*\}\}", lambda m: str(leg[m.group(1)]), name)
        result.append((name, leg))
    return result


class WorkflowContractTest(Base):
    """The catalogue must follow the workflows; these fail when they drift."""

    def jobs_of(self, name):
        import yaml

        return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))["jobs"]

    def test_every_pull_request_job_is_catalogued_leg_by_leg(self):
        for name, workflow in self.workflows.items():
            if not workflow.pull_request:
                continue
            for job_id, job in self.jobs_of(name).items():
                checks = {e["check"] for e in self.config["jobs"]
                          if (e["workflow"], e["job"]) == (name, job_id)}
                self.assertTrue(checks, f"{name}: job {job_id} is not catalogued")
                if not workflow.paths:
                    self.assertEqual(checks, {n for n, _ in job_legs(job_id, job)},
                                     f"{name}: {job_id}")

    def test_no_stale_catalogue_entry(self):
        for entry in self.config["jobs"]:
            if entry.get("optional") and entry["workflow"] not in self.workflows:
                continue
            self.assertIn(entry["workflow"], self.workflows)
            self.assertIn(entry["job"], self.workflows[entry["workflow"]].jobs)

    def test_required_checks_stay_unfiltered_and_unconditional(self):
        self.assertEqual(set(ci.REQUIRED_CHECKS), REQUIRED)
        for check in ci.REQUIRED_CHECKS:
            entry = next(e for e in self.config["jobs"] if e["check"] == check)
            workflow = self.workflows[entry["workflow"]]
            self.assertTrue(workflow.pull_request)
            self.assertEqual((workflow.paths, workflow.paths_ignore), ([], []))
            self.assertNotIn("if", self.jobs_of(entry["workflow"])[entry["job"]])

    def test_jobs_that_ignore_tests_configure_without_them(self):
        """Justifies skipping a job when only tests change."""
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertRegex(pyproject, r"(?m)^BUILD_TESTS = false$")
        for entry in self.config["jobs"]:
            consumes = set(entry.get("consumes", []))
            if entry.get("optional") and entry["workflow"] not in self.workflows:
                continue
            if not consumes or consumes & {"test-source", "ctest-data"}:
                continue
            job = self.jobs_of(entry["workflow"])[entry["job"]]
            leg = dict(job_legs(entry["job"], job))[entry["check"]]
            text = json.dumps([job.get("steps"), leg])
            if "cibuildwheel" in text or entry["check"] == CPPCHECK:
                continue  # configured by pyproject.toml / no configure at all
            if entry["job"] == "gui-build":
                text = leg["configure"]
            self.assertIn("BUILD_TESTS=OFF", text, entry["check"])

    def test_wheel_tests_match_the_cibuildwheel_command(self):
        rule = next(r for r in self.config["rules"] if r.get("name") == "wheel-tests")
        for workflow in ("release-check.yml", "release.yml", "macos-arm64.yml"):
            text = (WORKFLOWS / workflow).read_text(encoding="utf-8")
            command = re.search(r"CIBW_TEST_COMMAND: \"(.*)\"", text).group(1)
            files = re.findall(r"\{project\}/(tests/\S+\.py)", command)
            self.assertTrue(files, workflow)
            for path in files:
                self.assertTrue(ci.matches_any(path, rule["match"]), f"{workflow}: {path}")

    def test_installed_files_are_covered(self):
        text = (ROOT / "CMakeLists.txt").read_text(encoding="utf-8")
        block = text[text.index("# Preserve both current and historical license records"):]
        block = block[:block.index("DESTINATION")]
        files = re.findall(r"\$\{CMAKE_CURRENT_SOURCE_DIR\}/([^\"]+)\"", block)
        self.assertGreaterEqual(len(files), 6)
        for path in files:
            impact, _ = ci.static_impact(path, self.config)
            self.assertIn("installed-notices", impact.inputs, path)


class RepositoryTest(Base):
    """Known fixtures and coverage, searched in the real tree."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        repo = ci.Git(ROOT)
        cls.corpus = staticmethod(repo.corpus)
        cls.files = [f for f in repo.run("ls-files", "-z").split("\0") if f]

    def impacts(self, *paths):
        return ci.classify([ci.Change(p, "M") for p in paths], self.config,
                           self.corpus, ["HEAD"])

    def test_documents_read_by_tests(self):
        found = self.impacts("docs/cfr/guides/plo4_river_certification.md",
                             "docs/cfr/guides/work_priority_scheduling.md",
                             "docs/cfr/research/stud_draw_variant_metadata.json",
                             "docs/cfr/research/plo4_river_multi_size_manifest.json",
                             "research/fixtures/kuhn_poker_v1.json")
        guide = found["docs/cfr/guides/plo4_river_certification.md"]
        self.assertIn("ctest-data", guide.inputs)
        priority = found["docs/cfr/guides/work_priority_scheduling.md"]
        self.assertIn("solver-benchmark-smoke.yml", priority.workflows)
        for path in ("docs/cfr/research/stud_draw_variant_metadata.json",
                     "docs/cfr/research/plo4_river_multi_size_manifest.json",
                     "research/fixtures/kuhn_poker_v1.json"):
            self.assertIn("ctest-data", found[path].inputs, path)

    def test_main_trees_are_covered(self):
        trees = ("src/", "include/", "tests/", "bindings/", "docs/", "research/",
                 "benchmarks/", "tools/", "examples/", "cmake/")
        uncovered = [f for f in self.files
                     if f.startswith(trees) and not ci.static_impact(f, self.config)[0].covered
                     and not ci.is_infrastructure(f)]
        self.assertEqual(uncovered, [])


class GlobTest(unittest.TestCase):
    def test_github_semantics(self):
        self.assertTrue(ci.matches_any("a.md", ["**/*.md"]))
        self.assertTrue(ci.matches_any("a/b/c.md", ["**/*.md"]))
        self.assertTrue(ci.matches_any("src/a/b.c", ["src/**"]))
        self.assertFalse(ci.matches_any("src/a/b.c", ["src/*"]))
        self.assertFalse(ci.matches_any("xsrc/a.c", ["src/**"]))
        self.assertTrue(ci.matches_any("CMakeLists.txt", ["**/CMakeLists.txt"]))


class TrustedPolicyWorkflowTest(unittest.TestCase):
    def test_shadow_step_uses_base_planner_rules_and_workflows(self):
        import yaml

        workflow = yaml.safe_load((WORKFLOWS / "licensing-inventory.yml").read_text())
        steps = workflow["jobs"]["inventory"]["steps"]
        command = next(step["run"] for step in steps
                       if step.get("name") == "Change-impact plan (shadow, informational)")
        with tempfile.TemporaryDirectory() as temp:
            repo = Path(temp) / "repo"
            runner = Path(temp) / "runner"
            repo.mkdir()
            runner.mkdir()
            git(repo, "init", "-q")
            write(repo, "scripts/ci/change_impact.py", '''import argparse, json, pathlib
p = argparse.ArgumentParser()
for key in ("root", "base", "head", "base-ref", "head-repo", "base-repo", "output", "summary", "label"):
    p.add_argument("--" + key)
a = p.parse_args()
root = pathlib.Path(a.root)
result = ["base planner", (root / ".github/ci/change-impact.yml").read_text(),
          (root / ".github/workflows/test.yml").read_text()]
pathlib.Path(a.output).write_text(json.dumps(result))
''')
            write(repo, ".github/ci/change-impact.yml", "base rules")
            write(repo, ".github/workflows/test.yml", "base workflow")
            base = commit(repo)
            write(repo, "scripts/ci/change_impact.py", 'raise RuntimeError("head planner executed")\n')
            write(repo, ".github/ci/change-impact.yml", "head rules")
            write(repo, ".github/workflows/test.yml", "head workflow")
            head = commit(repo)
            git(repo, "remote", "add", "origin", str(repo))
            git(repo, "update-ref", "refs/pull/42/head", head)
            env = {**GIT_ENV, "RUNNER_TEMP": str(runner), "GITHUB_STEP_SUMMARY": str(runner / "summary"),
                   "BASE_SHA": base, "HEAD_SHA": head, "BASE_REF": "master", "HEAD_REPO": "o/r",
                   "BASE_REPO": "o/r", "PR_NUMBER": "42", "PR_LABELS": ""}
            result = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", command], cwd=repo,
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads((runner / "change-impact.json").read_text()),
                             ["base planner", "base rules", "base workflow"])
            self.assertEqual(list(runner.glob("ci-policy.*")), [])


if __name__ == "__main__":
    unittest.main()
