#!/usr/bin/env python3
"""Deterministic change-impact analysis for pull requests (SHADOW MODE).

Given two commits, classify every changed path with the rules of
.github/ci/change-impact.yml and print a JSON plan: impacted domains, the jobs
that consume those paths, why each one was selected, what else should still be
validated, and everything the tool could not prove.

The plan is informational. No workflow reads it to skip or condition a job.

Safety model: any uncertainty selects full validation. The guarantees below are
deliberately written here and not in the YAML file, so that editing the
configuration alone cannot weaken them:

* the required status checks of master are always selected;
* a change to CI infrastructure (workflows, ci/, scripts/ci/, this tool and
  its configuration) selects everything;
* an unmatched path, an unknown git status, a shallow clone, a missing or
  ambiguous merge base, an unproven stacked parent, a fork, or any internal
  error selects everything.
"""

from __future__ import annotations

import argparse
import functools
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

SCHEMA_VERSION = 1
DEFAULT_CONFIG = ".github/ci/change-impact.yml"

# Required status checks of master (branch protection). Never deselected.
REQUIRED_CHECKS = (
    "Linux GCC",
    "Linux Clang",
    "Windows MSVC",
    "Windows MinGW",
    "Native Tests (ubuntu-24.04-arm)",
    "Release Build & Tests",
    "ASan + UBSan (full suite)",
)

# Changes to the CI itself are never narrowed down.
INFRASTRUCTURE_PREFIXES = (".github/", "ci/", "scripts/ci/")

ZERO_SHA = "0" * 40
KNOWN_STATUSES = {"A", "M", "D", "T"}

# Directories and files that may execute, or feed something executed, in CI.
# They are searched for references to documentation, research and data files.
REFERRER_PREFIXES = (
    "tests/", "benchmarks/", "scripts/", "ci/", "research/", "examples/",
    "docs/cfr/", ".github/workflows/",
)
REFERRER_NAMES = {"CMakeLists.txt", "pyproject.toml", "conanfile.py"}
EXECUTABLE_SUFFIXES = (".py", ".sh", ".c", ".h", ".cpp", ".cmake", ".yml", ".yaml",
                       ".toml", ".ps1", ".bat", ".java")
GENERIC_BASENAMES = {
    "README.md", "index.md", "CMakeLists.txt", "__init__.py", "run.sh",
    "Dockerfile", "requirements.lock", "manifest.json", "summary.json",
}
# Records that list tracked paths without reading their content.
PATH_LISTINGS = {
    "docs/governance/copyright-provenance.json",
    "docs/governance/source-inventory.spdx.json",
}
# Scripts that only inventory files for the licensing job, which always runs.
LICENSING_REFERRERS = {
    "ci/licensing_inventory.py",
    "ci/cmake_source_area_report.py",
    "ci/research_image_license_leads.py",
    "tests/test_licensing_inventory.py",
}
VIA_LIMIT = 10
MAX_REFERENCE_DEPTH = 8


class Uncertain(Exception):
    """Something could not be established; the caller must select everything."""


@dataclass
class Change:
    path: str
    status: str
    renamed_from: str | None = None
    renamed_to: str | None = None


@dataclass
class Impact:
    """What one changed path means."""

    inputs: set = field(default_factory=set)
    domains: set = field(default_factory=set)
    workflows: set = field(default_factory=set)
    rules: list = field(default_factory=list)
    via: list = field(default_factory=list)
    full: list = field(default_factory=list)
    covered: bool = False


# --------------------------------------------------------------------------
# Globs and configuration
# --------------------------------------------------------------------------

@functools.lru_cache(maxsize=None)
def glob_to_regex(pattern: str) -> re.Pattern:
    """GitHub path-filter semantics: ** crosses directories, * does not."""
    out = []
    i = 0
    while i < len(pattern):
        char = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif char == "*":
            out.append("[^/]*")
            i += 1
        elif char == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(char))
            i += 1
    return re.compile("".join(out) + r"\Z")


def matches_any(path: str, patterns) -> bool:
    return any(glob_to_regex(p).match(path) for p in patterns)


def _load_yaml(path: Path):
    try:
        import yaml
    except ImportError as error:  # pragma: no cover - depends on the host
        raise Uncertain("PyYAML is not available, the rules cannot be read") from error
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise Uncertain(f"cannot read {path.name}: {type(error).__name__}") from error


def load_config(path: Path) -> dict:
    config = _load_yaml(path)
    if not isinstance(config, dict) or config.get("version") != SCHEMA_VERSION:
        raise Uncertain(f"unsupported configuration version in {path.name}")
    for key in ("rules", "jobs"):
        if not isinstance(config.get(key), list) or not config[key]:
            raise Uncertain(f"configuration key '{key}' is missing or empty")
    for rule in config["rules"]:
        if not rule.get("match"):
            raise Uncertain("a rule has no 'match' patterns")
    for job in config["jobs"]:
        if not all(job.get(k) for k in ("workflow", "job", "check")):
            raise Uncertain("a job entry lacks workflow, job or check")
    return config


@dataclass
class Workflow:
    name: str
    pull_request: bool
    paths: list
    paths_ignore: list
    jobs: list


def load_workflows(directory: Path) -> dict:
    """Read triggers and job ids, so existing path filters are never restated."""
    result = {}
    files = sorted(directory.glob("*.yml")) + sorted(directory.glob("*.yaml"))
    if not files:
        raise Uncertain("no workflow found")
    for path in files:
        data = _load_yaml(path)
        if not isinstance(data, dict):
            raise Uncertain(f"{path.name} is not a mapping")
        # YAML 1.1 reads the key `on` as boolean True.
        on = data.get("on", data.get(True))
        triggers = {}
        if isinstance(on, str):
            triggers = {on: None}
        elif isinstance(on, list):
            triggers = {key: None for key in on}
        elif isinstance(on, dict):
            triggers = on
        pr = triggers.get("pull_request") or {}
        result[path.name] = Workflow(
            name=path.name,
            pull_request="pull_request" in triggers or "pull_request_target" in triggers,
            paths=list(pr.get("paths") or []),
            paths_ignore=list(pr.get("paths-ignore") or []),
            jobs=list((data.get("jobs") or {}).keys()),
        )
    return result


# --------------------------------------------------------------------------
# Git
# --------------------------------------------------------------------------

class Git:
    def __init__(self, root: Path):
        self.root = Path(root)
        self._corpus: dict = {}

    def run_bytes(self, *args: str, ok=(0,), stdin=None) -> bytes:
        try:
            proc = subprocess.run(
                ["git", "-c", "core.quotepath=off", "-C", str(self.root), *args],
                input=stdin,
                capture_output=True,
                check=False,
            )
        except OSError as error:
            raise Uncertain(f"git cannot be run: {type(error).__name__}") from error
        if proc.returncode not in ok:
            message = proc.stderr.decode("utf-8", "replace").strip().splitlines()
            raise Uncertain(
                f"git {args[0]} failed ({proc.returncode}): {message[0] if message else ''}"
            )
        return proc.stdout

    def run(self, *args: str, ok=(0,)) -> str:
        return self.run_bytes(*args, ok=ok).decode("utf-8", "surrogateescape")

    def resolve(self, rev: str) -> str:
        if not rev or rev == ZERO_SHA or rev.startswith("-"):
            raise Uncertain(f"no usable commit to compare against ({rev or 'empty'})")
        return self.run("rev-parse", "--verify", f"{rev}^{{commit}}").strip()

    def is_shallow(self) -> bool:
        return self.run("rev-parse", "--is-shallow-repository").strip() != "false"

    def merge_base(self, base: str, head: str) -> str:
        found = self.run("merge-base", "--all", base, head, ok=(0, 1)).split()
        if len(found) != 1:
            raise Uncertain(f"expected one merge base, found {len(found)}")
        return found[0]

    def changes(self, old: str, new: str) -> list:
        """Changed paths between two trees. Renames count as delete plus add."""
        options = ("--name-status", "-z", "--ignore-submodules=none")
        raw = self.run("diff", "--no-renames", *options, old, new, "--")
        changes = [Change(path, status) for status, path in _pairs(raw)]
        by_path = {c.path: c for c in changes}
        fields = self.run("diff", "-M", *options, old, new, "--").split("\0")
        i = 0
        while i < len(fields) and fields[i]:
            if fields[i][0] in "RC":
                source, target = fields[i + 1], fields[i + 2]
                if target in by_path:
                    by_path[target].renamed_from = source
                if source in by_path:
                    by_path[source].renamed_to = target
                i += 3
            else:
                i += 2
        return changes

    def corpus(self, rev: str) -> dict:
        """{path: text} of every file at `rev` that may read another file."""
        if rev in self._corpus:
            return self._corpus[rev]
        wanted = []
        for record in self.run("ls-tree", "-r", "-z", "--full-tree", rev).split("\0"):
            if not record:
                continue
            meta, path = record.split("\t", 1)
            _, kind, blob = meta.split()
            if kind == "blob" and is_referrer(path):
                wanted.append((path, blob))
        request = "".join(f"{blob}\n" for _, blob in wanted).encode()
        raw = self.run_bytes("cat-file", "--batch", stdin=request)
        files, offset = {}, 0
        for path, _ in wanted:
            end = raw.index(b"\n", offset)
            header = raw[offset:end].split()
            if len(header) != 3:
                raise Uncertain(f"cannot read {path} at {rev}")
            size = int(header[2])
            data = raw[end + 1:end + 1 + size]
            offset = end + 1 + size + 1
            if b"\0" not in data:
                files[path] = data.decode("utf-8", "replace")
        self._corpus[rev] = files
        return files


def _pairs(raw: str):
    fields = raw.split("\0")
    if fields and fields[-1] == "":
        fields.pop()
    if len(fields) % 2:
        raise Uncertain("unexpected git diff output")
    return [(fields[i], fields[i + 1]) for i in range(0, len(fields), 2)]


# --------------------------------------------------------------------------
# Classification
# --------------------------------------------------------------------------

def is_infrastructure(path: str) -> bool:
    return path.startswith(INFRASTRUCTURE_PREFIXES)


def static_impact(path: str, config: dict) -> tuple:
    """Union of every matching rule. Returns (impact, follow_references)."""
    impact = Impact()
    follow = False
    for rule in config["rules"]:
        if not matches_any(path, rule["match"]):
            continue
        if matches_any(path, rule.get("exclude", [])):
            continue
        impact.rules.append(rule.get("name", rule["match"][0]))
        impact.inputs.update(rule.get("inputs", []))
        impact.domains.update(rule.get("domains", []))
        follow = follow or bool(rule.get("references"))
        # A rule carrying only domains is a label: it does not make a path known.
        if any(rule.get(k) for k in ("inputs", "references", "full", "covers")):
            impact.covered = True
        if rule.get("full"):
            impact.full.append(f"{path}: {rule['full']}")
    return impact, follow


# The planner's own probe paths and rules name files without reading them.
SELF_REFERENCES = (".github/ci/change-impact.yml", "scripts/ci/tests/test_change_impact.py")


def is_referrer(path: str) -> bool:
    if path in SELF_REFERENCES:
        return False
    if path.endswith(".md") or path.startswith("tests/unity/") or path in PATH_LISTINGS:
        return False
    name = path.rsplit("/", 1)[-1]
    return (path.startswith(REFERRER_PREFIXES) or name in REFERRER_NAMES
            or name.endswith(".cmake"))


def reference_patterns(path: str) -> list:
    """(literal token, regex) pairs that betray a use of `path` by another file.

    The token is a cheap substring pre-filter; the regex adds word boundaries.
    """
    boundary, end = r"(?:^|[^A-Za-z0-9_.-])", r"(?:$|[^A-Za-z0-9_-])"
    name = path.rsplit("/", 1)[-1]
    patterns = [(path, boundary + re.escape(path) + end)]
    if name not in GENERIC_BASENAMES:
        patterns.append((name, boundary + re.escape(name) + end))
    elif "/" in path:
        short = "/".join(path.split("/")[-2:])
        patterns.append((short, boundary + re.escape(short) + end))
    if name.endswith(".py") and name != "__init__.py":
        stem = name[:-3]
        patterns.append(
            (stem, r"(?:^|[\s;])(?:from|import)\s+(?:\w+\.)*" + re.escape(stem) + end)
        )
    parts = path.split("/")
    if parts[0] == "research" and len(parts) > 2:
        package = parts[1]
        patterns.append((package, r"research[./]" + re.escape(package) + end))
        patterns.append((package, "[\"']" + re.escape(package) + "[\"']"))
    return patterns


# `#define DOC "..."` and `#include "..."` start like a comment and are not one.
DIRECTIVE = re.compile(r"\s*#\s*(?:define|include|embed|if|ifdef|ifndef|elif|pragma)\b")


def _is_comment(line: str) -> bool:
    if DIRECTIVE.match(line):
        return False
    return line.lstrip().startswith(("#", "//", "/*", "*", "rem ", "REM "))


WORD = re.compile(r"[A-Za-z0-9_]+")


def _search(referrer: str, text: str, token: str, candidates: list, hits: set) -> None:
    """Add (referrer, target) for each candidate matched on a line of `text`."""
    start = text.find(token)
    while start != -1:
        first = text.rfind("\n", 0, start) + 1
        last = text.find("\n", start)
        last = len(text) if last == -1 else last
        pending = [(target, regex) for target, regex in candidates
                   if target != referrer and (referrer, target) not in hits]
        if not pending:
            return
        line = text[first:last]
        if not _is_comment(line):
            for target, regex in pending:
                if regex.search(line):
                    hits.add((referrer, target))
        start = text.find(token, last)


def follow_references(paths: list, config: dict, corpus, revs: list) -> dict:
    """Breadth-first closure: who reads each path, directly or indirectly.

    `corpus(rev)` returns {path: text} of the possible readers.
    Returns {path: Impact} holding only what the references add.
    """
    added = {p: Impact() for p in paths}
    # Which changed paths lead somewhere is a bit mask, so that a change of
    # hundreds of files costs one walk of the references, not one per file.
    visited = {p: 1 << i for i, p in enumerate(paths)}
    bit = dict(visited)
    frontier = dict(visited)  # target -> changed paths newly leading to it
    effects, readers, steps = {}, {}, {}
    # Word index: a pattern can only match a file holding every word of its
    # token, so its longest word tells which files are worth searching.
    files = [(referrer, text, set(WORD.findall(text)))
             for rev in revs for referrer, text in corpus(rev).items()]
    for _ in range(MAX_REFERENCE_DEPTH):
        if not frontier:
            break
        by_word: dict = {}
        for target in frontier:
            for token, pattern in reference_patterns(target):
                word = max(WORD.findall(token), key=len, default="")
                by_word.setdefault(word, {}).setdefault(token, []).append(
                    (target, re.compile(pattern)))
        hits = set()  # (referrer, target)
        for referrer, text, words in files:
            wanted = by_word.keys() & words
            if "" in by_word:  # a token without any word: always search it
                wanted = wanted | {""}
            for word in wanted:
                for token, candidates in by_word[word].items():
                    _search(referrer, text, token, candidates, hits)
        next_frontier: dict = {}
        for referrer, target in sorted(hits):
            if referrer not in effects:  # asked once per reader, not per path
                effect = Impact()
                effects[referrer] = (effect, _referrer_effect(referrer, config, effect))
            mask = frontier[target]
            step = f"{referrer} -> {target}"
            steps[step] = steps.get(step, 0) | mask
            readers[referrer] = readers.get(referrer, 0) | mask
            new = mask & ~visited.get(referrer, 0)
            if effects[referrer][1] and new:
                visited[referrer] = visited.get(referrer, 0) | new
                next_frontier[referrer] = next_frontier.get(referrer, 0) | new
        frontier = next_frontier
    for referrer, mask in readers.items():
        effect = effects[referrer][0]
        for path in _members(paths, mask):
            added[path].inputs |= effect.inputs
            added[path].workflows |= effect.workflows
            added[path].full.extend(r for r in effect.full if r not in added[path].full)
    listed = 0  # paths whose chain is already long enough to be reported
    for step, mask in steps.items():
        for path in _members(paths, mask & ~listed):
            added[path].via.append(step)
            if len(added[path].via) == VIA_LIMIT:
                listed |= bit[path]
    for mask in frontier.values():
        for path in _members(paths, mask):
            reason = f"{path}: reference chain is too deep to follow"
            if reason not in added[path].full:
                added[path].full.append(reason)
    return added


def _members(paths: list, mask: int):
    while mask:
        low = mask & -mask
        yield paths[low.bit_length() - 1]
        mask ^= low


def _referrer_effect(referrer: str, config: dict, impact: Impact) -> bool:
    """Record what being read by `referrer` implies; True if its readers matter."""
    name = referrer.rsplit("/", 1)[-1]
    if referrer.startswith(".github/workflows/"):
        impact.workflows.add(name)
        return False
    if referrer in LICENSING_REFERRERS:
        return False
    if referrer.startswith("tests/"):
        impact.inputs.add("ctest-data")
        return False
    if name == "CMakeLists.txt" or name.endswith(".cmake"):
        impact.inputs.add(
            "python-binding" if referrer.startswith("bindings/python/") else "native-library"
        )
        return False
    if name.endswith(EXECUTABLE_SUFFIXES):
        static, _ = static_impact(referrer, config)
        impact.inputs.update(static.inputs)
        impact.full.extend(static.full)
        if is_infrastructure(referrer):
            impact.full.append(f"read by CI infrastructure file {referrer}")
    # Data files propagate only through whoever reads them.
    return True


def classify(changes: list, config: dict, corpus=None, revs=(),
             already_full: bool = False) -> dict:
    """{path: Impact} for every change."""
    impacts, to_follow = {}, []
    for change in changes:
        path = change.path
        impact, follow = static_impact(path, config)
        if change.status not in KNOWN_STATUSES:
            impact.full.append(f"{path}: unknown change status '{change.status}'")
        if is_infrastructure(path):
            impact.domains.add("ci-infrastructure")
            impact.full.append(f"{path}: CI infrastructure changed")
        elif not impact.covered:
            impact.full.append(f"{path}: no rule covers this path")
        if follow and not impact.full:
            to_follow.append(path)
        impacts[path] = impact
    # References can only add jobs: once the plan is full they change nothing,
    # and on a large change the search is the expensive part.
    searched = not (already_full or any(i.full for i in impacts.values()))
    if to_follow and searched:
        if corpus is None or not revs:
            for path in to_follow:
                impacts[path].full.append(
                    f"{path}: references cannot be searched without a repository"
                )
        else:
            for path, extra in follow_references(to_follow, config, corpus, list(revs)).items():
                impact = impacts[path]
                impact.inputs.update(extra.inputs)
                impact.workflows.update(extra.workflows)
                impact.full.extend(extra.full)
                impact.via = extra.via
    for path, impact in impacts.items():
        if path.startswith("research/"):
            impact.domains.add(
                # Without the search, nothing shows the file is standalone.
                "research-standalone" if searched and "ctest-data" not in impact.inputs
                else "research-native-dependent"
            )
    return impacts


# --------------------------------------------------------------------------
# Plan
# --------------------------------------------------------------------------

def _sample(paths: list, limit: int = 3) -> str:
    more = f" (+{len(paths) - limit} more)" if len(paths) > limit else ""
    return ", ".join(paths[:limit]) + more


def select_jobs(impacts: dict, config: dict, workflows: dict, full: bool,
                labels=()) -> tuple:
    selected, skipped, complementary = [], [], []
    catalogued = {(e["workflow"], e["job"]) for e in config["jobs"]}
    entries = list(config["jobs"])
    # A job this catalogue does not know about is always selected.
    for name, workflow in sorted(workflows.items()):
        if not workflow.pull_request:
            continue
        for job in workflow.jobs:
            if (name, job) not in catalogued:
                entries.append({"workflow": name, "job": job, "check": job,
                                "uncatalogued": True})
    known_checks = {e["check"] for e in entries}
    for check in REQUIRED_CHECKS:
        if check not in known_checks:
            entries.append({"workflow": "unknown", "job": "unknown", "check": check,
                            "uncatalogued": True})

    for entry in entries:
        required = entry["check"] in REQUIRED_CHECKS
        present = workflows.get(entry["workflow"])
        if not required and not entry.get("uncatalogued") and (
                present is None or entry["job"] not in present.jobs):
            continue  # the job no longer exists; its successor has its own entry
        # A required check can never be turned into an opt-in by the catalogue.
        when = "pull_request" if required else entry.get("when", "pull_request")
        workflow = workflows.get(entry["workflow"])
        consumes = set(entry.get("consumes", []))
        reasons = []
        if required:
            reasons.append("required status check of master, never removed")
        if entry.get("uncatalogued"):
            reasons.append("job absent from the catalogue")
        if entry.get("always"):
            reasons.append("cheap inventory job that reads the whole tree")
        impact_reasons = []
        hit = sorted(p for p, i in impacts.items() if i.inputs & consumes)
        if hit:
            shared = sorted(set().union(*(impacts[p].inputs for p in hit)) & consumes)
            impact_reasons.append(f"consumes {', '.join(shared)}: {_sample(hit)}")
        read = sorted(p for p, i in impacts.items() if entry["workflow"] in i.workflows)
        if read:
            impact_reasons.append(f"{entry['workflow']} reads: {_sample(read)}")
        unstarted = []  # read by the job, but outside the filter that starts it
        if workflow and workflow.paths:
            matched = sorted(p for p in impacts if matches_any(p, workflow.paths))
            if matched:
                impact_reasons.append(f"path filter of {workflow.name}: {_sample(matched)}")
            else:
                unstarted = sorted(
                    p for p in impacts if matches_any(p, entry.get("extra_paths", []))
                )
            if unstarted:
                complementary.append(
                    f"{entry['check']} ({entry['workflow']}): reads {_sample(unstarted)}, "
                    "but its path filter does not start it"
                )
        reasons += impact_reasons
        record = {
            "id": f"{entry['workflow']}/{entry['job']}/{entry['check']}",
            "workflow": entry["workflow"],
            "job": entry["job"],
            "check": entry["check"],
            "required_status_check": required,
            "impacted": bool(impact_reasons),
            "reasons": reasons,
        }
        if when == "schedule":
            if impact_reasons:
                complementary.append(
                    f"{entry['check']} ({entry['workflow']}) runs on schedule only"
                )
            continue
        if when == "label":
            if entry.get("label") in labels:
                record["reasons"] = reasons or [f"label {entry.get('label')} is set"]
                selected.append(record)
            elif impact_reasons or full:
                complementary.append(
                    f"{entry['check']} ({entry['workflow']}): opt in with the "
                    f"'{entry.get('label')}' label; otherwise it runs on push and nightly"
                )
            continue
        if full and not reasons:
            record["reasons"] = ["full validation"]
        if record["reasons"]:
            selected.append(record)
        else:
            record["reasons"] = [
                "its path filter does not start it" if unstarted
                else "no changed path is an input of this job"
            ]
            skipped.append(record)
    return selected, skipped, complementary


def build_plan(changes: list, config: dict, workflows: dict, corpus=None, revs=(),
               uncertainties=(), context=None, labels=()) -> dict:
    uncertainties = list(uncertainties)
    impacts = {}
    try:
        impacts = classify(changes, config, corpus, revs, bool(uncertainties))
    except Uncertain as error:
        uncertainties.append(str(error))
    if not changes and not uncertainties:
        uncertainties.append("the diff is empty, which a pull request should not produce")
    reasons = list(uncertainties)
    for path in sorted(impacts):
        reasons.extend(impacts[path].full)
    reasons = list(dict.fromkeys(reasons))
    full = bool(reasons)
    selected, skipped, complementary = select_jobs(impacts, config, workflows, full, labels)
    inputs = set().union(*(i.inputs for i in impacts.values()))
    for item in config.get("complementary", []):
        if full or inputs & set(item["when"]):
            complementary.append(item["validation"])
    by_path = {c.path: c for c in changes}
    changed = []
    for path, impact in sorted(impacts.items()):
        change = by_path[path]
        record = {"path": path, "status": change.status, "rules": impact.rules,
                  "inputs": sorted(impact.inputs), "domains": sorted(impact.domains)}
        if change.renamed_from:
            record["renamed_from"] = change.renamed_from
        if change.renamed_to:
            record["renamed_to"] = change.renamed_to
        if impact.via:
            record["read_by"] = impact.via[:VIA_LIMIT]
        changed.append(record)
    return {
        "schema_version": SCHEMA_VERSION,
        "mode": "shadow",
        "context": context or {},
        "full_validation": full,
        "full_validation_reasons": reasons,
        "uncertainties": uncertainties,
        "impacted_domains": sorted(set().union(*(i.domains for i in impacts.values()))),
        "impacted_inputs": sorted(inputs),
        "required_jobs": selected,
        "skippable_jobs": skipped,
        "complementary_validations": list(dict.fromkeys(complementary)),
        "changed_paths": changed,
        "notes": [],
    }


def plan_revisions(root: Path, config_path: Path, base: str, head: str,
                   base_ref: str | None = None, default_branch: str = "master",
                   default_ref: str | None = None, fork: bool = False,
                   parent_validated: str | None = None, labels=()) -> dict:
    """Plan for base...head. A git problem yields a full plan, not an error."""
    context = {"base": base, "head": head, "base_ref": base_ref,
               "default_branch": default_branch, "fork": fork}
    uncertainties, changes, notes, views = [], [], [], {}
    config = load_config(config_path)
    workflows = load_workflows(root / ".github" / "workflows")
    git = Git(root)
    corpus, revs = None, []
    try:
        if git.is_shallow():
            raise Uncertain("shallow clone: the merge base cannot be trusted")
        base_sha, head_sha = git.resolve(base), git.resolve(head)
        merge_base = git.merge_base(base_sha, head_sha)
        context.update(base=base_sha, head=head_sha, merge_base=merge_base)
        changes = git.changes(merge_base, head_sha)
        corpus, revs = git.corpus, [head_sha, merge_base]
        behind = int(git.run("rev-list", "--count", f"{merge_base}..{base_sha}"))
        context["commits_behind_base"] = behind
        if behind:
            notes.append(
                f"the base branch has {behind} commit(s) after the merge base; the "
                "plan covers this change only, not its interaction with them"
            )
    except (Uncertain, ValueError) as error:
        uncertainties.append(str(error))

    if fork:
        uncertainties.append(
            "fork pull request: the planner and its rules come from untrusted code"
        )
    stacked = bool(base_ref) and base_ref != default_branch
    context["stacked"] = stacked
    if stacked:
        validated = parent_validated is not None and parent_validated == context.get("base")
        if not validated:
            uncertainties.append(
                f"stacked pull request on '{base_ref}': the parent has no proven validation"
            )
        if revs:
            # Informational views, so a stack stays readable in shadow mode.
            starts = {"incremental": context["merge_base"]}
            try:
                trunk = git.resolve(default_ref or f"origin/{default_branch}")
                starts["cumulative"] = git.merge_base(trunk, context["head"])
            except Uncertain as error:
                notes.append(f"cumulative view unavailable: {error}")
            for label, start in starts.items():
                try:
                    view = build_plan(git.changes(start, context["head"]), config,
                                      workflows, git.corpus, [context["head"], start],
                                      labels=labels)
                except Uncertain as error:
                    notes.append(f"{label} view unavailable: {error}")
                    continue
                views[label] = {
                    "from": start,
                    "changed_path_count": len(view["changed_paths"]),
                    "full_validation": view["full_validation"],
                    "impacted_domains": view["impacted_domains"],
                    "required_jobs": [j["id"] for j in view["required_jobs"]],
                }

    plan = build_plan(changes, config, workflows, corpus, revs, uncertainties, context, labels)
    plan["notes"] = notes + [
        "retargeting a pull request does not re-run pull_request workflows "
        "(the 'edited' type is not subscribed): a plan is valid for its base only"
    ]
    if views:
        plan["stacked_views"] = views
    return plan


def fallback_plan(reason: str, context=None) -> dict:
    """Used when even the configuration cannot be read."""
    return {
        "schema_version": SCHEMA_VERSION,
        "mode": "shadow",
        "context": context or {},
        "full_validation": True,
        "full_validation_reasons": [reason],
        "uncertainties": [reason],
        "impacted_domains": [],
        "impacted_inputs": [],
        "required_jobs": [{"check": c, "required_status_check": True,
                           "reasons": ["full validation"]} for c in REQUIRED_CHECKS],
        "skippable_jobs": [],
        "complementary_validations": ["run every workflow: no plan could be computed"],
        "changed_paths": [],
        "notes": [],
    }


def markdown_summary(plan: dict) -> str:
    lines = [
        "## Change impact (shadow mode, no job is skipped)",
        "",
        f"- Full validation: **{'yes' if plan['full_validation'] else 'no'}**",
        f"- Impacted domains: {', '.join(plan['impacted_domains']) or 'none'}",
        f"- Jobs the plan keeps: {len(plan['required_jobs'])}; "
        f"would be skippable: {len(plan['skippable_jobs'])}",
    ]
    for reason in plan["full_validation_reasons"][:10]:
        lines.append(f"- Full because: {reason}")
    if plan["skippable_jobs"]:
        lines += ["", "Skippable: " + ", ".join(j["check"] for j in plan["skippable_jobs"])]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--root", default=".", type=Path)
    parser.add_argument("--config", type=Path, help=f"default: ROOT/{DEFAULT_CONFIG}")
    parser.add_argument("--base", required=True, help="base commit of the change")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--base-ref", help="name of the target branch")
    parser.add_argument("--default-branch", default="master")
    parser.add_argument("--default-ref", help="default: origin/<default-branch>")
    parser.add_argument("--head-repo", help="owner/name of the head repository")
    parser.add_argument("--base-repo", help="owner/name of the base repository")
    parser.add_argument("--parent-validated", help="base SHA proven fully validated")
    parser.add_argument("--label", action="append", default=[])
    parser.add_argument("--output", type=Path, help="also write the JSON here")
    parser.add_argument("--summary", type=Path, help="append a Markdown summary here")
    args = parser.parse_args(argv)

    fork = bool(args.base_repo) and args.head_repo != args.base_repo
    try:
        plan = plan_revisions(
            args.root, args.config or args.root / DEFAULT_CONFIG, args.base, args.head,
            base_ref=args.base_ref, default_branch=args.default_branch,
            default_ref=args.default_ref, fork=fork,
            parent_validated=args.parent_validated, labels=args.label,
        )
    except Exception as error:  # any failure means: validate everything
        plan = fallback_plan(f"{type(error).__name__}: {error}",
                             {"base": args.base, "head": args.head})
    text = json.dumps(plan, indent=2, ensure_ascii=True) + "\n"
    sys.stdout.write(text)
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    if args.summary:
        # A file name need not be valid UTF-8; the summary must still be written.
        with args.summary.open("a", encoding="utf-8", errors="backslashreplace") as handle:
            handle.write(markdown_summary(plan))
    return 0


if __name__ == "__main__":
    sys.exit(main())
