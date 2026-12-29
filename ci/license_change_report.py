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


def build_report(base, head, changes, manifest):
    records = manifest.get("tracked_files")
    if manifest.get("schema_version") != 1 or not isinstance(records, list):
        raise ValueError("invalid provenance inventory")
    recorded = {}
    for record in records:
        path = record.get("path")
        if not isinstance(path, str) or path in recorded:
            raise ValueError("invalid or duplicate provenance path")
        recorded[path] = record
    entries = []
    for status, path in sorted(changes, key=lambda change: change[1]):
        record = recorded.get(path)
        if status == "D":
            disposition = "removed_check_distribution_notices"
        elif record is None:
            disposition = "unrecorded_needs_provenance"
        else:
            disposition = "changed_needs_review"
        entries.append({
            "path": path, "change": status, "component": component_for(path),
            "source_area": source_area_for(path), "disposition": disposition,
            "inventory_review_status": record.get("review_status") if record else None,
        })
    return {
        "schema": "pe-license-change-report/v1", "base": base, "head": head,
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
        report = build_report(base, head, changes, manifest)
        args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps(report["counts"], sort_keys=True))
        return 0
    except (OSError, ValueError, TypeError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(2, f"license change report: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
