#!/usr/bin/env python3
"""Summarize how configured CMake graphs cover provenance review areas."""

import argparse
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INVENTORY = ROOT / "docs/governance/copyright-provenance.json"
GRAPHS = {
    "baseline": ROOT / "docs/governance/cmake-target-graph.json",
    "darwin-release-profile": ROOT / "docs/governance/cmake-target-graph-release-macos-arm64.json",
}
OUTPUT = ROOT / "docs/governance/cmake-source-area-coverage.json"


def build_profile_report(graph, tracked_files):
    """Cross-reference one codemodel snapshot with tracked path classifications."""
    tracked_areas = {item["path"]: item["source_area"] for item in tracked_files}
    inventory_counts = {}
    for area in tracked_areas.values():
        inventory_counts[area] = inventory_counts.get(area, 0) + 1

    area_sources = {}
    unmapped = set()
    generated_or_external = set()
    target_source_entries = 0
    dependency_edges = 0
    for target in graph.get("targets", []):
        dependency_edges += len(target.get("dependencies", []))
        for source in target.get("sources", []):
            target_source_entries += 1
            path = source["path"]
            if path in tracked_areas:
                area = tracked_areas[path]
                entry = area_sources.setdefault(area, {"paths": set(), "targets": set(), "entries": 0})
                entry["paths"].add(path)
                entry["targets"].add(target["name"])
                entry["entries"] += 1
                continue
            if source.get("generated") or path.startswith(("$BUILD/", "$EXTERNAL/")):
                generated_or_external.add(path)
                continue
            if path not in tracked_areas:
                unmapped.add(path)

    all_areas = sorted(set(inventory_counts) | set(area_sources))
    areas = []
    for area in all_areas:
        entry = area_sources.get(area, {"paths": set(), "targets": set(), "entries": 0})
        paths = entry["paths"]
        areas.append({
            "source_area": area,
            "tracked_path_count": inventory_counts.get(area, 0),
            "distinct_tracked_paths_in_targets": len(paths),
            "source_entries_in_targets": entry["entries"],
            "target_count": len(entry["targets"]),
            "target_names": sorted(entry["targets"]),
            "tracked_paths_not_in_this_profile": inventory_counts.get(area, 0) - len(paths),
        })

    return {
        "configuration": graph.get("configuration", "unknown"),
        "host_profile": graph.get("host_profile", {}),
        "cmake_options": graph.get("cmake_options", {}),
        "target_count": len(graph.get("targets", [])),
        "target_source_entry_count": target_source_entries,
        "target_dependency_edge_count": dependency_edges,
        "mapped_distinct_tracked_source_count": sum(item["distinct_tracked_paths_in_targets"] for item in areas),
        "generated_or_external_source_path_count": len(generated_or_external),
        "unmapped_source_path_count": len(unmapped),
        "unmapped_source_path_examples": sorted(unmapped)[:20],
        "areas": areas,
    }


def generate_report(inventory_path=INVENTORY, graphs=GRAPHS):
    inventory = json.loads(Path(inventory_path).read_text(encoding="utf-8"))
    tracked_files = inventory.get("tracked_files", [])
    return {
        "schema_version": 1,
        "description": (
            "Path-to-target source coverage for configured CMake profiles. "
            "Path areas and build edges are review navigation evidence, not legal conclusions."
        ),
        "profiles": {
            name: build_profile_report(
                json.loads(Path(graph_path).read_text(encoding="utf-8")), tracked_files
            )
            for name, graph_path in sorted(graphs.items())
        },
        "limitations": [
            "A path absent from a configured graph may be optional, data-only, a header, or excluded by that profile; omission does not establish a license boundary.",
            "CMake target and source edges do not establish authorship, copyright ownership, legal independence, license compatibility, or redistribution rights.",
            "The snapshots represent only the named configured host profiles and do not resolve imported/runtime dependencies or package payloads.",
        ],
    }


def main():
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--write", action="store_true", help="write the committed coverage report")
    action.add_argument("--check", action="store_true", help="fail if the committed report is stale")
    args = parser.parse_args()
    rendered = json.dumps(generate_report(), indent=2) + "\n"
    if args.write:
        OUTPUT.write_text(rendered, encoding="utf-8")
        print(f"Wrote CMake source-area coverage report to {OUTPUT.relative_to(ROOT)}")
        return 0
    if not OUTPUT.is_file() or OUTPUT.read_text(encoding="utf-8") != rendered:
        print("CMake source-area coverage report is stale; run with --write and review the result.")
        return 1
    print("CMake source-area coverage report matches the configured graphs and provenance inventory.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
