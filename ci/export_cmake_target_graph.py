#!/usr/bin/env python3
"""Export target source/dependency edges from a CMake file API codemodel."""

import argparse
import json
from pathlib import Path


def export(index_path):
    index_path = Path(index_path).resolve()
    reply_dir = index_path.parent
    index = json.loads(index_path.read_text(encoding="utf-8"))
    codemodel_ref = next(item for item in index["objects"] if item["kind"] == "codemodel")
    codemodel = json.loads((reply_dir / codemodel_ref["jsonFile"]).read_text(encoding="utf-8"))
    source_root = Path(codemodel["paths"]["source"])
    configuration = codemodel["configurations"][0]
    targets = []
    for ref in configuration["targets"]:
        target = json.loads((reply_dir / ref["jsonFile"]).read_text(encoding="utf-8"))
        sources = []
        for source in target.get("sources", []):
            path = Path(source["path"])
            if not path.is_absolute():
                path = source_root / path
            try:
                path = path.resolve().relative_to(source_root.resolve()).as_posix()
            except ValueError:
                path = source["path"]
            sources.append({"path": path, "generated": source.get("isGenerated", False)})
        targets.append({
            "name": target["name"],
            "type": target["type"],
            "sources": sorted(sources, key=lambda item: item["path"]),
            "dependencies": sorted(
                dependency["id"].split("::", 1)[0]
                for dependency in target.get("dependencies", [])
            ),
            "artifacts": [artifact["path"] for artifact in target.get("artifacts", [])],
        })
    return {
        "schema_version": 1,
        "generator": index["cmake"]["generator"]["name"],
        "cmake_version": index["cmake"]["version"]["string"],
        "configuration": configuration.get("name", "single-config"),
        "limitations": [
            "Snapshot of one configured build: BUILD_TESTS/EXAMPLES/BINDINGS/GPU were off; BUILD_SHARED_LIBS was on.",
            "Target/source/link edges describe build structure, not copyright ownership, legal independence, license compatibility, or redistribution rights.",
            "System/imported dependency versions and exact runtime redistributions are not resolved by the CMake codemodel.",
        ],
        "targets": sorted(targets, key=lambda item: item["name"]),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("index", help="CMake file API index-*.json")
    parser.add_argument("output", help="Output JSON file")
    args = parser.parse_args()
    Path(args.output).write_text(json.dumps(export(args.index), indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
