#!/usr/bin/env python3
"""Report-only consistency checks for the reviewed licensing inventory."""

import json
import hashlib
import re
from datetime import date, datetime, timezone
import tomllib
import subprocess  # nosec: Git is invoked with fixed internal arguments and shell disabled.
import sys
import shutil
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs/governance/copyright-provenance.json"


def git_output(*arguments, text=True):
    """Run an allowlisted Git query through a resolved executable path."""
    allowed_commands = {"ls-files", "ls-tree", "diff", "log", "show", "rev-parse"}
    if not arguments or arguments[0] not in allowed_commands:
        raise ValueError("unsupported Git query in provenance inventory")
    if any(not isinstance(argument, str) or "\0" in argument for argument in arguments):
        raise ValueError("Git query arguments must be NUL-free strings")
    git_path = shutil.which("git")
    if git_path is None:
        raise FileNotFoundError("git executable is required for provenance inventory")
    resolved_git = Path(git_path).resolve()
    environment = os.environ.copy()
    environment["PATH"] = str(resolved_git.parent)
    result = subprocess.run(  # nosec B603, B607: static Git command; allowlisted arguments; shell disabled.
        ["git", *arguments],  # nosec B607: PATH is restricted to the resolved Git executable directory.
        env=environment,
        cwd=ROOT,
        check=True,
        shell=False,
        stdout=subprocess.PIPE,
        text=text,
    )
    return result.stdout


def load_manifest(path=MANIFEST):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schema_version") != 1 or not isinstance(data.get("records"), list):
        raise ValueError("unsupported or malformed provenance manifest")
    validate_dependency_exceptions(data.get("dependency_exceptions", []))
    record_ids = set()
    for record in data["records"]:
        if not record.get("id") or not record.get("paths"):
            raise ValueError("each record needs an id and at least one path")
        if record["id"] in record_ids:
            raise ValueError(f"duplicate provenance record {record['id']}")
        record_ids.add(record["id"])
        if record.get("review_status") == "reviewed" and not record.get("license_expression"):
            raise ValueError(f"reviewed record {record['id']} needs a license expression")
        if record.get("review_status") == "reviewed" and (
                not record.get("license_evidence") or not record.get("copyright_holders")):
            raise ValueError(f"reviewed record {record['id']} needs license evidence and copyright holders")
    paths_seen = set()
    for item in data.get("tracked_files", []):
        if not item.get("path") or not item.get("review_status"):
            raise ValueError("each tracked file needs a path and review_status")
        if item["path"] in paths_seen:
            raise ValueError(f"duplicate tracked path {item['path']}")
        paths_seen.add(item["path"])
        if item["review_status"] not in ("unreviewed", "reviewed"):
            raise ValueError(f"invalid review status for {item['path']}")
        if item["review_status"] == "unreviewed" and (not item.get("owner") or not item.get("remediation")):
            raise ValueError(f"unreviewed file {item['path']} needs an owner and remediation path")
        if item["review_status"] == "unreviewed" and item.get("license_expression") is not None:
            raise ValueError(f"unreviewed file {item['path']} must not assert a license")
        if item["review_status"] == "reviewed" and not item.get("license_expression"):
            raise ValueError(f"reviewed file {item['path']} needs a license expression")
        if item["review_status"] == "reviewed" and (
                item["license_expression"] in ("NOASSERTION", "NONE") or
                not item.get("evidence") or not item.get("copyright_holders")):
            raise ValueError(f"reviewed file {item['path']} needs license evidence and copyright holders")
    validate_component_assessments(data)
    return data


def validate_dependency_exceptions(exceptions):
    """Require every dependency exception to have exact scope and dated review evidence."""
    if not isinstance(exceptions, list):
        raise ValueError("dependency_exceptions must be a list")
    identifiers = set()
    for exception in exceptions:
        if not isinstance(exception, dict):
            raise ValueError("each dependency exception must be an object")
        required = (
            "id", "name", "versions_or_constraints", "rationale", "evidence",
            "approved_by", "approved_on", "expires_on", "status",
        )
        missing = [field for field in required if not exception.get(field)]
        if missing:
            raise ValueError(
                f"dependency exception is missing required review fields: {', '.join(missing)}"
            )
        for field in ("id", "name", "rationale", "approved_by"):
            if not isinstance(exception[field], str) or not exception[field].strip():
                raise ValueError(f"dependency exception {field} must be a non-empty string")
        if exception["id"] in identifiers:
            raise ValueError(f"duplicate dependency exception id: {exception['id']}")
        identifiers.add(exception["id"])
        if exception["status"] != "approved":
            raise ValueError(f"dependency exception {exception['id']} is not approved")
        versions = exception["versions_or_constraints"]
        if not isinstance(versions, list) or not versions or not all(
            isinstance(item, str) and item.strip() for item in versions
        ):
            raise ValueError(
                f"dependency exception {exception['id']} needs a non-empty scoped version list"
            )
        if len(set(versions)) != len(versions):
            raise ValueError(f"dependency exception {exception['id']} has duplicate version scopes")
        if not isinstance(exception["evidence"], list) or not all(
            isinstance(item, str) and item.strip() for item in exception["evidence"]
        ):
            raise ValueError(f"dependency exception {exception['id']} needs evidence references")
        try:
            approved_on = date.fromisoformat(exception["approved_on"])
            expires_on = date.fromisoformat(exception["expires_on"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"dependency exception {exception['id']} needs ISO dates") from exc
        if expires_on < approved_on:
            raise ValueError(f"dependency exception {exception['id']} expires before approval")


def active_dependency_exceptions(exceptions, as_of=None):
    as_of = date.fromisoformat(as_of) if isinstance(as_of, str) else (as_of or date.today())
    return [
        item for item in exceptions
        if date.fromisoformat(item["approved_on"]) <= as_of
        and date.fromisoformat(item["expires_on"]) >= as_of
    ]


def validate_component_assessments(manifest):
    """Require review summaries to match their per-file path classifications."""
    tracked_files = manifest.get("tracked_files", [])
    if not tracked_files:
        return
    for path_field, assessment_field, label in (
        ("component", "component_assessments", "component"),
        ("source_area", "source_area_assessments", "source area"),
    ):
        expected = {}
        for item in tracked_files:
            value = item.get(path_field)
            if not value:
                raise ValueError(f"tracked file {item['path']} needs a {label}")
            expected[value] = expected.get(value, 0) + 1
        observed = {}
        for assessment in manifest.get(assessment_field, []):
            value = assessment.get(path_field)
            if not value or value in observed:
                raise ValueError(f"{assessment_field} need unique {label} names")
            if assessment.get("review_status") != "unreviewed":
                raise ValueError(f"{label} {value} must remain unreviewed")
            if assessment.get("license_expression") is not None:
                raise ValueError(f"unreviewed {label} {value} must not assert a license")
            if not assessment.get("owner") or not assessment.get("remediation"):
                raise ValueError(f"{label} {value} needs an owner and remediation path")
            count = assessment.get("tracked_path_count")
            if not isinstance(count, int) or isinstance(count, bool) or count <= 0:
                raise ValueError(f"{label} {value} needs a positive tracked_path_count")
            observed[value] = count
        if observed != expected:
            missing = sorted(set(expected) - set(observed))
            stale = sorted(set(observed) - set(expected))
            mismatched = sorted(value for value in set(expected) & set(observed)
                                if expected[value] != observed[value])
            raise ValueError(
                f"{assessment_field} do not match tracked files: "
                f"missing={missing}, stale={stale}, count_mismatches={mismatched}"
            )


def tracked_paths():
    output = git_output("ls-files", "-z", text=False)
    return {p.decode("utf-8") for p in output.split(b"\0") if p}


def upstream_baseline_paths():
    baseline = "aa6873bbae9a2591a477acd3954fb980219f05b0"
    output = git_output("ls-tree", "-r", "--name-only", "-z", baseline, text=False)
    return {p.decode("utf-8") for p in output.split(b"\0") if p}


def upstream_path_relations():
    baseline = "aa6873bbae9a2591a477acd3954fb980219f05b0"
    output = git_output("diff", "--name-status", "-M", "--find-copies", baseline, "HEAD")
    relations = {}
    for line in output.splitlines():
        fields = line.split("\t")
        if not fields:
            continue
        status = fields[0]
        if status.startswith("R") or status.startswith("C"):
            relations[fields[2]] = {"status": status, "upstream_path": fields[1]}
        elif len(fields) > 1 and status in {"M", "A", "T"}:
            relations[fields[1]] = {"status": status, "upstream_path": fields[1] if status == "M" else None}
    return relations


def first_additions():
    output = git_output("log", "--all", "--diff-filter=A", "--format=%H %ad", "--date=short", "--name-only")
    additions = {}
    current = None
    for line in output.splitlines():
        if re.fullmatch(r"[0-9a-f]{40} \d{4}-\d{2}-\d{2}", line):
            current = line
        elif line and current and line not in additions:
            additions[line] = current
    return additions


def git_history_evidence(paths):
    output = git_output("log", "--all", "--find-renames=50", "--format=%H%x09%an", "--name-status")
    return parse_git_history_evidence(output, paths)


def parse_git_history_evidence(output, paths):
    tracked = set(paths)
    evidence = {path: {"commit_count": 0, "recent_commits": [], "git_author_names": []}
                for path in tracked}
    commit = None
    author = None
    for line in output.splitlines():
        header = re.fullmatch(r"([0-9a-f]{40})\t(.*)", line)
        if header:
            commit, author = header.groups()
            continue
        fields = line.split("\t")
        if len(fields) < 2 or not commit:
            continue
        status = fields[0]
        changed_paths = [fields[2]] if status.startswith(("R", "C")) and len(fields) > 2 else fields[1:]
        for path in set(changed_paths) & tracked:
            entry = evidence[path]
            entry["commit_count"] += 1
            if len(entry["recent_commits"]) < 10:
                entry["recent_commits"].append(commit)
            if author and author not in entry["git_author_names"] and len(entry["git_author_names"]) < 10:
                entry["git_author_names"].append(author)
    for entry in evidence.values():
        entry["limit"] = (
            "Current-path Git history and author fields are review leads only; "
            "rename/copy detection and commit attribution do not establish origin, "
            "authorship, ownership, or license. Recent commits and authors are capped at 10."
        )
    return evidence


def configured_dependencies():
    findings = {}
    versions = {}
    patterns = re.compile(r"find_package\(\s*([A-Za-z0-9_+-]+)", re.IGNORECASE)
    paths = (ROOT / "CMakeLists.txt", *sorted((ROOT / "cmake").glob("*.cmake")),
                 *sorted((ROOT / "src").rglob("CMakeLists.txt")),
                 *sorted((ROOT / "bindings").rglob("CMakeLists.txt")),
                 *sorted((ROOT / "tools").rglob("CMakeLists.txt")),
                 *sorted((ROOT / ".github/workflows").glob("*.yml")),
                 *sorted((ROOT / ".github/workflows").glob("*.yaml")),
                 ROOT / "ci/artifact_sbom.py",
                 *sorted((ROOT / "research").rglob("Dockerfile")),
                 *sorted((ROOT / "research").rglob("requirements.lock")))
    for path in paths:
        try:
            contents = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for name in patterns.findall(contents):
            findings.setdefault(name.lower(), set()).add(path.relative_to(ROOT).as_posix())
        if re.search(r"\bdpkg-deb\b", contents):
            findings.setdefault("dpkg-deb", set()).add(path.relative_to(ROOT).as_posix())
        for image, version in container_image_references(contents):
            key = "container-image:" + image
            findings.setdefault(key, set()).add(path.relative_to(ROOT).as_posix())
            versions.setdefault(key, set()).add(version)
        for name, version in re.findall(
            r"\bpip install\s+(?!-)([A-Za-z0-9_][A-Za-z0-9_.-]*)(?:==([^\s]+))?", contents
        ):
            normalized = re.sub(r"[-_.]+", "-", name).lower()
            findings.setdefault(normalized, set()).add(path.relative_to(ROOT).as_posix())
            if version:
                versions.setdefault(normalized, set()).add(version)
        if path.name == "requirements.lock":
            for name, version in re.findall(r"^([A-Za-z0-9_.-]+)==([^\s;]+)", contents, re.M):
                normalized = re.sub(r"[-_.]+", "-", name).lower()
                versions.setdefault(normalized, set()).add(version)
                findings.setdefault(normalized, set()).add(path.relative_to(ROOT).as_posix())
    try:
        pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        for requirement in pyproject.get("build-system", {}).get("requires", []):
            match = re.match(r"([A-Za-z0-9_.-]+)(.*)", requirement)
            if match:
                name = re.sub(r"[-_.]+", "-", match.group(1)).lower()
                findings.setdefault(name, set()).add("pyproject.toml")
                constraint = match.group(2).strip()
                if constraint:
                    versions.setdefault(name, set()).add(constraint)
    except (OSError, tomllib.TOMLDecodeError):
        findings.setdefault("<pyproject-invalid>", set()).add("pyproject.toml")
    try:
        manifest = json.loads((ROOT / "vcpkg.json").read_text(encoding="utf-8"))
        def visit(value):
            if isinstance(value, dict):
                for dep in value.get("dependencies", []):
                    name = dep if isinstance(dep, str) else dep.get("name")
                    if name:
                        findings.setdefault(str(name).lower(), set()).add("vcpkg.json")
                for child in value.values():
                    visit(child)
            elif isinstance(value, list):
                for child in value:
                    visit(child)
        visit(manifest)
    except (OSError, ValueError):
        findings.setdefault("<vcpkg-manifest-invalid>", set()).add("vcpkg.json")
    return [{"name": name, "versions_or_constraints": sorted(versions.get(name, set())),
             "evidence": sorted(paths), "license_review_status": "unreviewed"}
            for name, paths in sorted(findings.items())]


def container_image_references(contents):
    """Find pinned OCI image references in Dockerfiles and workflow commands."""
    references = set()
    contents = re.sub(r"\\\s*\n\s*", " ", contents)
    from_pattern = re.compile(r"(?im)^\s*FROM\s+(?:--platform=\S+\s+)?([^\s]+)")
    refs = set(from_pattern.findall(contents))
    if re.search(r"\bdocker\s+(?:run|pull)\b", contents):
        registry_pattern = re.compile(
            r"(?<![A-Za-z0-9_])((?:[A-Za-z0-9._-]+/)+[A-Za-z0-9._-]+):"
            r"([A-Za-z0-9][A-Za-z0-9._-]*)(@sha256:[0-9a-f]{64})?"
        )
        refs.update(
            f"{image}:{tag}{digest}"
            for image, tag, digest in registry_pattern.findall(contents)
        )
    for ref in refs:
        image_ref, _, digest = ref.partition("@")
        image, separator, tag = image_ref.rpartition(":")
        if not separator:
            continue
        references.add((image, tag + ("@" + digest if digest else "")))
    return sorted(references)


def header_observations(path):
    try:
        text = (ROOT / path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {"status": "not_text_or_unreadable", "spdx_lines": [], "copyright_lines": []}
    lines = text.splitlines()[:80]
    spdx = [line.strip() for line in lines if "SPDX-License-Identifier:" in line]
    copyright_lines = [line.strip() for line in lines if re.search(r"copyright\s*(\(c\)|©|:)", line, re.I)]
    return {"status": "scanned_first_80_lines", "spdx_lines": spdx, "copyright_lines": copyright_lines[:10]}


def unrecorded_dependencies(current, recorded, exceptions=(), as_of=None):
    def keys(items):
        return {
            (item["name"], tuple(sorted(item.get("versions_or_constraints", []))))
            for item in items
        }
    missing = keys(current) - keys(recorded)
    approved = active_dependency_exceptions(exceptions, as_of)
    excepted = keys(approved)
    missing -= excepted
    return [f"{name}{' '+','.join(versions) if versions else ''}" for name, versions in sorted(missing)]


def inventory_drift(current_paths, recorded_paths):
    return sorted(set(current_paths) - set(recorded_paths)), sorted(set(recorded_paths) - set(current_paths))


def refresh_inventory(manifest, paths):
    """Update scope without replacing existing reviews or inventing provenance."""
    previous = {item["path"]: item for item in manifest.get("tracked_files", [])}
    entries = []
    for path in sorted(paths):
        if path in previous:
            entries.append(previous[path])
            continue
        entries.append({
            "path": path, "component": component_for(path), "source_area": source_area_for(path),
            "review_status": "unreviewed", "historical_path_status": "not_assessed",
            "historical_path_evidence": "Origin and upstream lineage have not been assessed.",
            "header_observations": header_observations(path), "license_expression": None,
            "evidence": [], "copyright_holders": [], "owner": "maintainers",
            "remediation": "Review file history, headers, origins, generated inputs, and distribution role.",
        })
    manifest["tracked_files"] = entries
    for field, assessment_field, remediation in (
        ("component", "component_assessments", "Review component paths, origins, rights and license evidence."),
        ("source_area", "source_area_assessments", "Trace source paths to build targets and review their origins and rights."),
    ):
        old = {row[field]: row for row in manifest.get(assessment_field, [])}
        counts = {}
        for item in entries:
            counts[item[field]] = counts.get(item[field], 0) + 1
        manifest[assessment_field] = [
            {**old.get(name, {field: name, "review_status": "unreviewed", "license_expression": None,
                              "owner": "maintainers", "remediation": remediation}), "tracked_path_count": count}
            for name, count in sorted(counts.items())
        ]
    validate_component_assessments(manifest)
    return manifest


def validate_notice_files(root=ROOT):
    required = ("LICENSE", "LICENCE", "THIRD_PARTY_NOTICES.md")
    missing = [name for name in required if not (Path(root) / name).is_file()]
    if missing:
        raise ValueError("required license/notice files missing: " + ", ".join(missing))


def write_spdx():
    paths = sorted(tracked_paths())
    files = []
    for index, name in enumerate(paths):
        # An SPDX document cannot include a stable checksum of itself.
        if name == "docs/governance/source-inventory.spdx.json":
            continue
        path = ROOT / name
        if not path.is_file():  # Includes gitlinks whose submodule is uninitialized.
            continue
        content = path.read_bytes()
        files.append({
            "fileName": "./" + name,
            "SPDXID": f"SPDXRef-File-{index}",
            "checksums": [
                # SPDX Tools 0.8.5 requires SHA1; usedforsecurity disables cryptographic use.
                {
                    "algorithm": "SHA1",
                    "checksumValue": hashlib.sha1(content, usedforsecurity=False).hexdigest(),  # nosemgrep
                },
                {"algorithm": "SHA256", "checksumValue": hashlib.sha256(content).hexdigest()},
            ],
            "licenseConcluded": "NOASSERTION",
            "licenseInfoInFiles": ["NOASSERTION"],
            "copyrightText": "NOASSERTION",
        })
    commit_time = git_output("show", "-s", "--format=%cI", "HEAD").strip()
    created = datetime.fromisoformat(commit_time).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    doc = {
        "spdxVersion": "SPDX-2.3",
        "dataLicense": "CC0-1.0",
        "SPDXID": "SPDXRef-DOCUMENT",
        "name": "poker-eval-tracked-source",
        "documentNamespace": "https://github.com/jejellyroll-fr/poker-eval/spdx/" +
        git_output("rev-parse", "HEAD").strip(),
        "creationInfo": {
            "creators": ["Tool: ci/licensing_inventory.py"],
            "created": created,
            "comment": "Conservative source inventory; NOASSERTION means license and copyright review is unresolved.",
        },
        "packages": [{
            "name": "poker-eval tracked source",
            "SPDXID": "SPDXRef-Package",
            "downloadLocation": "NOASSERTION",
            "filesAnalyzed": True,
            "licenseConcluded": "NOASSERTION",
            "licenseDeclared": "NOASSERTION",
            "copyrightText": "NOASSERTION",
        }],
        "files": files,
        "relationships": [
            {"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES", "relatedSpdxElement": "SPDXRef-Package"},
            *[{"spdxElementId": "SPDXRef-Package", "relationshipType": "CONTAINS", "relatedSpdxElement": item["SPDXID"]} for item in files],
        ],
    }
    (ROOT / "docs/governance/source-inventory.spdx.json").write_text(
        json.dumps(doc, indent=2) + "\n", encoding="utf-8"
    )


def main():
    writing_inventory = "--write-inventory" in sys.argv
    manifest = (
        json.loads(MANIFEST.read_text(encoding="utf-8"))
        if writing_inventory else load_manifest()
    )
    if manifest.get("schema_version") != 1 or not isinstance(manifest.get("records"), list):
        raise ValueError("unsupported or malformed provenance manifest")
    if writing_inventory:
        validate_dependency_exceptions(manifest.get("dependency_exceptions", []))
    validate_notice_files()
    paths = tracked_paths()
    if "--refresh-inventory" in sys.argv:
        refreshed = refresh_inventory(manifest, paths)
        MANIFEST.write_text(json.dumps(refreshed, indent=2) + "\n", encoding="utf-8")
        print(f"Refreshed {len(paths)} tracked paths; new entries remain unreviewed.")
        return 0
    if "--write-sbom" in sys.argv:
        write_spdx()
        print("Wrote conservative SPDX 2.3 source inventory with unresolved license/copyright assertions.")
        return 0
    if writing_inventory:
        baseline_paths = upstream_baseline_paths()
        relations = upstream_path_relations()
        additions = first_additions()
        git_history = git_history_evidence(paths)
        manifest.setdefault("dependency_exceptions", [])
        manifest["tracked_files"] = [
            {
                "path": path,
                "component": component_for(path),
                "source_area": source_area_for(path),
                "review_status": "unreviewed",
                "historical_path_status": (
                    "present_at_upstream_merge_base" if path in baseline_paths
                    else "introduced_after_upstream_merge_base"
                ),
                "historical_path_evidence": "Git tree comparison only; does not determine derivation, authorship, or license.",
                "upstream_diff_relation": relations.get(path, {"status": "unmatched", "upstream_path": None}),
                "upstream_diff_limit": "Git similarity-based rename/copy detection; candidate lineage only, not a legal derivative-work finding.",
                "first_path_addition": additions.get(path),
                "addition_evidence_limit": "Git path history; rename/copy detection is not performed and this is not authorship or provenance proof.",
                "git_history_evidence": git_history[path],
                "header_observations": header_observations(path),
                "license_expression": None,
                "evidence": [],
                "copyright_holders": [],
                "owner": "maintainers",
                "remediation": "Review file history, headers, origins, generated inputs, and distribution role.",
            }
            for path in sorted(paths)
        ]
        component_counts = {}
        for item in manifest["tracked_files"]:
            component_counts[item["component"]] = component_counts.get(item["component"], 0) + 1
        manifest["component_assessments"] = [
            {
                "component": component,
                "tracked_path_count": count,
                "review_status": "unreviewed",
                "license_expression": None,
                "owner": "maintainers",
                "remediation": (
                    "Review every listed path for origin, authorship, rights, license evidence, "
                    "generated inputs, and distribution role before assigning a license."
                ),
            }
            for component, count in sorted(component_counts.items())
        ]
        source_area_counts = {}
        for item in manifest["tracked_files"]:
            area = item["source_area"]
            source_area_counts[area] = source_area_counts.get(area, 0) + 1
        manifest["source_area_assessments"] = [
            {
                "source_area": area,
                "tracked_path_count": count,
                "review_status": "unreviewed",
                "license_expression": None,
                "owner": "maintainers",
                "remediation": (
                    "Trace this path-derived source area to build targets, package payloads, "
                    "origins, authorship, rights, and license evidence before assigning a license."
                ),
            }
            for area, count in sorted(source_area_counts.items())
        ]
        manifest["configured_dependencies"] = configured_dependencies()
        MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        print(f"Recorded {len(paths)} tracked paths as inventory scope; classifications remain unresolved.")
        return 0
    recorded = {item["path"] for item in manifest.get("tracked_files", [])}
    missing, stale = inventory_drift(paths, recorded)
    if missing or stale:
        print("REPORT ONLY: provenance inventory differs from the tracked file set")
        for path in missing[:30]:
            print(f"UNRECORDED {path}")
        for path in stale[:30]:
            print(f"NO_LONGER_TRACKED {path}")
        print(f"tracked={len(paths)} recorded={len(recorded)} new={len(missing)} stale={len(stale)}")
    else:
        print(f"Inventory covers all {len(paths)} tracked paths (license review status remains per manifest).")
    all_exceptions = manifest.get("dependency_exceptions", [])
    exceptions = active_dependency_exceptions(all_exceptions)
    active_ids = {item["id"] for item in exceptions}
    for exception in all_exceptions:
        if exception["id"] not in active_ids and date.fromisoformat(exception["expires_on"]) < date.today():
            print(
                "EXPIRED_DEPENDENCY_EXCEPTION "
                f"{exception['id']} {exception['name']} expired_on={exception['expires_on']}"
            )
    for exception in exceptions:
        print(
            "REVIEWED_DEPENDENCY_EXCEPTION "
            f"{exception['id']} {exception['name']} approved_by={exception['approved_by']} "
            f"expires_on={exception['expires_on']}"
        )
    new_dependencies = unrecorded_dependencies(
        configured_dependencies(), manifest.get("configured_dependencies", []), exceptions
    )
    if new_dependencies:
        print("REPORT ONLY: newly observed build dependency declarations:")
        for name in new_dependencies:
            print(f"UNREVIEWED_DEPENDENCY {name}")
    # This gate intentionally reports drift but never treats it as an approval
    # or fails CI until a reviewed baseline and exception process are adopted.
    return 0


def component_for(path):
    if path.startswith(("src/", "include/")):
        return "native-library"
    if path.startswith("bindings/"):
        return "bindings"
    if path.startswith("tests/"):
        return "tests-fixtures-submodules"
    if path.startswith("benchmarks/"):
        return "benchmarks-data"
    if path.startswith("research/") or path.startswith("notebooks/"):
        return "research-artifacts"
    if path.startswith(("docs/", "examples/")):
        return "documentation-examples"
    if path.startswith(("tools/", "ci/", "scripts/")):
        return "tools-ci-scripts"
    if path.startswith(".github/"):
        return "automation"
    return "build-packaging-repository-metadata"


def source_area_for(path):
    """Group paths into directory-derived review areas, not legal components."""
    module_names = {
        "core": "core-legacy-evaluation",
        "equity": "equity",
        "range": "ranges",
        "distributions": "distributions-tables",
        "engine": "game-engine-betting",
        "games": "game-models",
        "economics": "economics-icm",
        "solver": "solver-cfr",
        "gpu": "gpu",
        "ofc": "ofc",
        "utils": "utilities",
        "deck": "card-model-deck",
    }
    parts = path.split("/")
    if parts[0] == "src" and len(parts) > 2:
        return module_names.get(parts[1], f"source-{parts[1]}")
    if parts[:2] == ["include", "poker_eval"]:
        if len(parts) > 3:
            return module_names.get(parts[2], f"public-{parts[2]}")
        return "public-api"
    if parts[0] == "bindings":
        return f"binding-{parts[1]}" if len(parts) > 2 else "binding-root"
    if parts[0] == "tests":
        return f"tests-{parts[1]}" if len(parts) > 2 else "tests-root"
    if parts[0] in {"benchmarks", "research", "notebooks", "tools", "scripts"}:
        return f"{parts[0]}-{parts[1]}" if len(parts) > 2 else f"{parts[0]}-root"
    return f"repository-{component_for(path)}"


def cli():
    try:
        return main()
    except (OSError, ValueError, json.JSONDecodeError, subprocess.CalledProcessError) as exc:
        print(f"Inventory check failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(cli())
