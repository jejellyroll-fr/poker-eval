#!/usr/bin/env python3
"""Trace configured CMake target dependencies to provenance review records."""

import argparse
from collections import Counter, deque
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PROFILES = {
    "baseline": ROOT / "docs/governance/cmake-target-graph.json",
    "darwin-release": ROOT / "docs/governance/cmake-target-graph-release-macos-arm64.json",
}
INVENTORY = ROOT / "docs/governance/copyright-provenance.json"


def _index(rows, field):
    result = {}
    for row in rows:
        key = row[field]
        if not isinstance(key, str) or not key or key in result:
            raise ValueError(f"invalid or duplicate {field}: {key!r}")
        result[key] = row
    return result


def target_report(graph, inventory, roots):
    """Follow configured build edges, retaining a shortest path to each target.

    CMake codemodel dependencies can include build-order edges. They do not
    establish link, distribution, ownership or licensing boundaries.
    """
    if graph.get("schema_version") != 1 or inventory.get("schema_version") != 1:
        raise ValueError("unsupported graph or inventory schema")
    targets = _index(graph["targets"], "name")
    files = _index(inventory["tracked_files"], "path")
    roots = sorted(set(roots))
    if not roots or any(root not in targets for root in roots):
        raise ValueError("every requested target must exist in the configured graph")
    reports = {}
    for root in roots:
        paths = {root: (root,)}
        queue = deque([root])
        unresolved = set()
        while queue:
            name = queue.popleft()
            for dependency in sorted(targets[name].get("dependencies", [])):
                if dependency not in targets:
                    unresolved.add((name, dependency))
                elif dependency not in paths:
                    paths[dependency] = (*paths[name], dependency)
                    queue.append(dependency)

        sources = {}
        for name in sorted(paths):
            for source in targets[name].get("sources", []):
                path = source["path"]
                if path not in sources:
                    record = files.get(path)
                    if record is not None:
                        status = record.get("review_status", "unknown")
                    elif source.get("generated") or path.startswith(("$BUILD/", "$EXTERNAL/")):
                        status = "generated_or_external_unmapped"
                    else:
                        status = "not_in_inventory"
                    sources[path] = {
                        "path": path, "status": status,
                        "source_area": record.get("source_area") if record else None,
                        "component": record.get("component") if record else None,
                        "license_expression": (record.get("license_expression")
                                               if record and status == "reviewed" else None),
                        "evidence": record.get("evidence", []) if record else [],
                        "owner": record.get("owner") if record else None,
                        "remediation": record.get("remediation") if record else None,
                        "targets": set(),
                    }
                sources[path]["targets"].add(name)
        rows = [dict(sources[path], targets=sorted(sources[path]["targets"]))
                for path in sorted(sources)]
        reports[root] = {
            "targets": [{"name": name, "type": targets[name]["type"],
                         "dependency_path": paths[name]} for name in sorted(paths)],
            "unresolved_edges": [{"from": a, "to": b} for a, b in sorted(unresolved)],
            "source_status_counts": dict(sorted(Counter(row["status"] for row in rows).items())),
            "sources": rows,
        }
    return {
        "schema": "pe-target-provenance/v1", "configuration": graph.get("configuration"),
        "host_profile": graph.get("host_profile", {}), "targets": reports,
        "limitations": [
            "CMake dependencies may include build-order edges and omit imported or runtime dependencies.",
            "Source review status does not establish licensing of a combined work or a package.",
            "Only sources present in this configured graph are covered; headers and package contents need separate review.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=PROFILES, default="baseline")
    parser.add_argument("--target", action="append", required=True)
    parser.add_argument("--output", type=Path, help="write JSON instead of printing it")
    args = parser.parse_args()
    try:
        graph = json.loads(PROFILES[args.profile].read_text(encoding="utf-8"))
        inventory = json.loads(INVENTORY.read_text(encoding="utf-8"))
        result = json.dumps(target_report(graph, inventory, args.target), indent=2) + "\n"
        if args.output:
            args.output.write_text(result, encoding="utf-8")
        else:
            print(result, end="")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"target provenance report: {error}\n")


if __name__ == "__main__":
    main()
