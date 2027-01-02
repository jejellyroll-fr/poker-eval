#!/usr/bin/env python3
"""Report provenance review needs for a Git change without assigning rights."""

import argparse
import json
import re
import subprocess  # nosec B404  # nosemgrep
from pathlib import Path

if __package__:
    from .licensing_inventory import component_for, git_output, source_area_for
else:
    from licensing_inventory import component_for, git_output, source_area_for

MANIFEST_PATH = "docs/governance/copyright-provenance.json"


def commit_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", value):
        raise ValueError("a full lowercase commit ID is required")
    resolved = git_output("rev-parse", "--verify", value + "^{commit}").strip()
    if resolved != value:
        raise ValueError("the supplied ID must identify a commit directly")
    return resolved


def parse_changes(raw):
    """Parse NUL-delimited name-status output with rename detection disabled."""
    fields = raw.split(b"\0")
    if fields[-1] != b"" or len(fields) % 2 != 1:
        raise ValueError("malformed Git name-status output")
    result = []
    for offset in range(0, len(fields) - 1, 2):
        status = fields[offset].decode("ascii")
        path = fields[offset + 1].decode("utf-8", errors="surrogateescape")
        if status not in {"A", "M", "D", "T"} or not path:
            raise ValueError("unsupported Git change status")
        result.append((status, path))
    return result


def parse_tree(raw):
    """Read exact Git object identities, including modes and submodules."""
    entries = {}
    for entry in raw.split(b"\0"):
        if not entry:
            continue
        try:
            metadata, path = entry.split(b"\t", 1)
            mode, kind, oid = metadata.decode("ascii").split(" ")
            path = path.decode("utf-8", errors="surrogateescape")
        except (ValueError, UnicodeError) as error:
            raise ValueError("malformed Git tree entry") from error
        if (not path or path in entries or (mode, kind) not in (
                ("100644", "blob"), ("100755", "blob"), ("120000", "blob"), ("160000", "commit")) or
                not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", oid)):
            raise ValueError("invalid or duplicate Git tree entry")
        entries[path] = {"mode": mode, "type": kind, "object_id": oid}
    return entries


def build_report(base, head, changes, manifest, base_tree=None, head_tree=None):
    records = manifest.get("tracked_files")
    if manifest.get("schema_version") != 1 or not isinstance(records, list):
        raise ValueError("invalid provenance inventory")
    recorded = {}
    for record in records:
        path = record.get("path")
        if not isinstance(path, str) or path in recorded:
            raise ValueError("invalid or duplicate provenance path")
        recorded[path] = record
    if (base_tree is None) != (head_tree is None):
        raise ValueError("both Git trees are required")
    prior_blobs = {}
    if base_tree is not None:
        for path, obj in base_tree.items():
            if obj["type"] == "blob":
                prior_blobs.setdefault(obj["object_id"], []).append(path)
    entries = []
    for status, path in sorted(changes, key=lambda change: change[1]):
        record = recorded.get(path)
        if status == "D":
            disposition = "removed_check_distribution_notices"
        elif record is None:
            disposition = "unrecorded_needs_provenance"
        else:
            disposition = "changed_needs_review"
        entry = {
            "path": path, "change": status, "component": component_for(path),
            "source_area": source_area_for(path), "disposition": disposition,
            "inventory_review_status": record.get("review_status") if record else None,
        }
        if base_tree is not None:
            before, after = base_tree.get(path), head_tree.get(path)
            if ((status == "A" and (before or not after)) or
                    (status == "D" and (not before or after)) or
                    (status in ("M", "T") and (not before or not after or before == after))):
                raise ValueError(f"change disagrees with Git trees: {path}")
            entry["before"], entry["after"] = before, after
            entry["identical_base_blob_paths"] = sorted(prior_blobs.get(after["object_id"], [])) if (
                status == "A" and after["type"] == "blob") else []
        entries.append(entry)
    return {
        "schema": "pe-license-change-report/v2", "base": base, "head": head,
        "mode": "report_only", "changes": entries,
        "counts": {kind: sum(row["disposition"] == kind for row in entries) for kind in (
            "removed_check_distribution_notices", "unrecorded_needs_provenance", "changed_needs_review")},
        "license_or_rights_inferred": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        base, head = commit_id(args.base), commit_id(args.head)
        changes = parse_changes(git_output("diff", "--name-status", "-z", "--no-renames",
                                           base, head, "--", text=False))
        manifest = json.loads(git_output("show", f"{head}:{MANIFEST_PATH}"))
        trees = [parse_tree(git_output("ls-tree", "-r", "-z", "--full-tree", commit, text=False))
                 for commit in (base, head)]
        report = build_report(base, head, changes, manifest, *trees)
        args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps(report["counts"], sort_keys=True))
        return 0
    except (OSError, ValueError, TypeError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(2, f"license change report: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
