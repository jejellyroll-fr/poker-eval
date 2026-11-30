#!/usr/bin/env python3
"""Generate the preset portion of the solver capability matrix from registry.c."""

import argparse
import json
import re
from pathlib import Path


PRESET_ROW = re.compile(
    r'\{\s*PE_PRESET_(?P<enum>[A-Z0-9_]+),\s*"(?P<name>[^"]+)"\s*,\s*'
    r'PE_TRAVERSAL_(?P<traversal>[A-Z0-9_]+)\s*,\s*'
    r'PE_REGRET_(?P<regret>[A-Z0-9_]+)\s*,\s*'
    r'PE_POLICY_(?P<policy>[A-Z0-9_]+)\s*,\s*'
    r'PE_AVG_(?P<averaging>[A-Z0-9_]+)\s*,\s*(?P<experimental>[01])\s*\}',
    re.MULTILINE,
)

TRAVERSALS = {
    "FULL_SCALAR": "full-scalar",
    "FULL_VECTOR": "full-vector",
    "CHANCE_VECTOR": "chance-vector",
    "EXTERNAL_SAMPLING": "external-sampling",
    "OUTCOME_SAMPLING": "outcome-sampling",
}


def generate(registry_path, metadata_path):
    source = registry_path.read_text(encoding="utf-8")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    rows = []
    for match in PRESET_ROW.finditer(source):
        row = match.groupdict()
        name = row["name"]
        if name not in metadata["presets"]:
            raise ValueError(f"preset {name!r} has no validation metadata")
        row_metadata = metadata["presets"][name]
        traversal = row["traversal"]
        if traversal not in TRAVERSALS:
            raise ValueError(f"preset {name!r} uses unknown traversal {traversal!r}")
        rows.append({
            "name": name,
            "registry_enum": row["enum"],
            "status": row_metadata["implementation"],
            "experimental_in_registry": row["experimental"] == "1",
            "registered_algorithm_tuple": {
                "traversal": TRAVERSALS[traversal],
                "regret": row["regret"].lower().replace("_", "-"),
                "policy": row["policy"].lower().replace("_", "-"),
                "averaging": row["averaging"].lower().replace("_", "-"),
            },
            "quality_validation": row_metadata["quality_validation"],
            "execution_combinations": "not_enumerated_by_this_artifact",
        })

    registered = {row["name"] for row in rows}
    declared = set(metadata["presets"])
    if registered != declared:
        missing_metadata = sorted(registered - declared)
        stale_metadata = sorted(declared - registered)
        raise ValueError(
            f"preset metadata drift: missing={missing_metadata}, stale={stale_metadata}"
        )
    return {
        "schema_version": metadata["schema_version"],
        "source_of_registered_tuples": "src/solver/domain/registry.c:k_preset_table",
        "source_of_validation_status": "docs/cfr/research/solver_capability_metadata.json",
        "presets": rows,
        "research_only_methods": metadata["research_only_methods"],
        "coverage_tests": metadata["coverage_tests"],
        "oracle_status": metadata["oracle_status"],
        "execution_cross_product": metadata["execution_cross_product"],
        "contract": metadata["contract"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", default="src/solver/domain/registry.c")
    parser.add_argument("--metadata", default="docs/cfr/research/solver_capability_metadata.json")
    parser.add_argument("--output", default="docs/cfr/research/solver_capability_matrix.json")
    parser.add_argument("--check", action="store_true",
                        help="fail if the committed JSON differs from regenerated output")
    args = parser.parse_args()
    result = generate(Path(args.registry), Path(args.metadata))
    serialized = json.dumps(result, indent=2, sort_keys=True) + "\n"
    output = Path(args.output)
    if args.check:
        if not output.exists() or output.read_text(encoding="utf-8") != serialized:
            raise SystemExit("capability matrix is stale; regenerate it with this script")
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(serialized, encoding="utf-8")


if __name__ == "__main__":
    main()
