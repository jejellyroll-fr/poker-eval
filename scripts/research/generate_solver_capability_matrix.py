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
TRAVERSAL_LANES = {
    "FULL_SCALAR": "reference-scalar",
    "FULL_VECTOR": "full-vector",
    "CHANCE_VECTOR": "chance-sampled-vector",
    "EXTERNAL_SAMPLING": "external-sampling",
    "OUTCOME_SAMPLING": "outcome-sampling",
}


def _enum_tokens(header_path, enum_type, prefix):
    source = header_path.read_text(encoding="utf-8")
    match = re.search(
        r"typedef\s+enum\s*\{(?P<body>.*?)\}\s*" + re.escape(enum_type) + r"\s*;",
        source,
        re.DOTALL,
    )
    if not match:
        raise ValueError(f"could not find enum {enum_type} in {header_path}")
    body = re.sub(r"/\*.*?\*/|//[^\n]*", "", match.group("body"), flags=re.DOTALL)
    return [token for token in re.findall(r"\b" + re.escape(prefix) + r"([A-Z0-9_]+)", body)
            if not token.endswith("COUNT")]


def _schedule_name_values(source_path, function_name):
    source = source_path.read_text(encoding="utf-8")
    function = re.search(
        r"const\s+char\s*\*\s*" + re.escape(function_name)
        + r"\s*\([^)]*\)\s*\{(?P<body>.*?)\n\}",
        source,
        re.DOTALL,
    )
    if not function:
        raise ValueError(f"could not find name function {function_name} in {source_path}")
    cases = re.findall(
        r"case\s+[A-Z0-9_]+_SCHEDULE_(?P<enum>[A-Z0-9_]+)\s*:\s*"
        r'return\s+"(?P<name>[^"]+)"\s*;',
        function.group("body"),
    )
    if cases:
        return {name: enum.lower() for enum, name in cases if name != "unknown"}
    names = re.search(r"names\[\]\s*=\s*\{(?P<items>.*?)\}", function.group("body"), re.DOTALL)
    if names:
        return {name: name for name in re.findall(r'"([^"]+)"', names.group("items"))}
    raise ValueError(f"could not find schedule-name mapping for {function_name}")


def _schedule_axes(root):
    dcfr_header = root / "include/poker_eval/solver/pe_regret_dcfr.h"
    pcfr_header = root / "include/poker_eval/solver/pe_solver_config.h"
    dcfr_values = _enum_tokens(dcfr_header, "pe_dcfr_schedule_t", "PE_DCFR_SCHEDULE_")
    pcfr_values = _enum_tokens(pcfr_header, "pe_pcfr_schedule_t", "PE_PCFR_SCHEDULE_")
    dcfr_names = _schedule_name_values(root / "src/solver/domain/regret_dcfr.c", "pe_dcfr_schedule_name")
    pcfr_names = _schedule_name_values(root / "src/solver/domain/registry.c", "pe_pcfr_schedule_name")
    if set(dcfr_names) != {value.lower() for value in dcfr_values} or \
            set(pcfr_names) != {value.lower() for value in pcfr_values}:
        raise ValueError("schedule enum and public schedule-name table differ in length")
    return dcfr_names, pcfr_names


def _axis_values(root, header_path, enum_type, prefix, source_path, function_name):
    values = _enum_tokens(root / header_path, enum_type, prefix)
    source = (root / source_path).read_text(encoding="utf-8")
    function = re.search(
        r"const\s+char\s*\*\s*" + re.escape(function_name)
        + r"\s*\([^)]*\)\s*\{(?P<body>.*?)\n\}",
        source,
        re.DOTALL,
    )
    if not function:
        raise ValueError(f"could not find axis name function {function_name}")
    body = function.group("body")
    array = re.search(r"names\[\]\s*=\s*\{(?P<items>.*?)\}", body, re.DOTALL)
    if array:
        names = re.findall(r'"([^"]+)"', array.group("items"))
        if len(names) != len(values):
            raise ValueError(f"enum and name-array lengths differ for {enum_type}")
        mapping = dict(zip((value.lower() for value in values), names))
    else:
        mapping = {}
        for value, name in re.findall(
            r"case\s+" + re.escape(prefix) + r"([A-Z0-9_]+)\s*:\s*"
            r"(?:name\s*=\s*)?\"([^\"]+)\"",
            body,
        ):
            if not value.endswith("COUNT"):
                mapping[value.lower()] = name
        if set(mapping) != {value.lower() for value in values}:
            raise ValueError(f"enum and switch-name mapping differ for {enum_type}")
    return [
        {"enum": prefix + value, "name": mapping[value.lower()],
         "combination_coverage": "not_enumerated"}
        for value in values
    ]


def generate(registry_path, metadata_path, root):
    source = registry_path.read_text(encoding="utf-8")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    rows = []
    pcfr_schedule_assignments = {
        preset: schedule.lower()
        for preset, schedule in re.findall(
            r"preset\s*==\s*PE_PRESET_([A-Z0-9_]+)\s*\)\s*"
            r"inout->pcfr_schedule\s*=\s*PE_PCFR_SCHEDULE_([A-Z0-9_]+)",
            source,
        )
    }
    expected_pcfr = metadata.get("preset_parameters", {})
    actual_pcfr = {
        next(match.group("name") for match in PRESET_ROW.finditer(source)
             if match.group("enum") == preset): {"pcfr_schedule": schedule}
        for preset, schedule in pcfr_schedule_assignments.items()
    }
    if actual_pcfr != expected_pcfr:
        raise ValueError(f"preset schedule metadata drift: actual={actual_pcfr}, expected={expected_pcfr}")

    for match in PRESET_ROW.finditer(source):
        row = match.groupdict()
        name = row["name"]
        if name not in metadata["presets"]:
            raise ValueError(f"preset {name!r} has no validation metadata")
        row_metadata = metadata["presets"][name]
        traversal = row["traversal"]
        if traversal not in TRAVERSALS:
            raise ValueError(f"preset {name!r} uses unknown traversal {traversal!r}")
        if traversal not in TRAVERSAL_LANES:
            raise ValueError(f"preset {name!r} has no lane classification")
        rows.append({
            "name": name,
            "registry_enum": row["enum"],
            "status": row_metadata["implementation"],
            "experimental_in_registry": row["experimental"] == "1",
            "lane": TRAVERSAL_LANES[traversal],
            "registered_algorithm_tuple": {
                "traversal": TRAVERSALS[traversal],
                "regret": row["regret"].lower().replace("_", "-"),
                "policy": row["policy"].lower().replace("_", "-"),
                "averaging": row["averaging"].lower().replace("_", "-"),
            },
            "specialized_parameters": actual_pcfr.get(name, {}),
            "quality_validation": row_metadata["quality_validation"],
            "execution_combinations": "solver_resolver_matrix.json",
        })

    registered = {row["name"] for row in rows}
    declared = set(metadata["presets"])
    if registered != declared:
        missing_metadata = sorted(registered - declared)
        stale_metadata = sorted(declared - registered)
        raise ValueError(
            f"preset metadata drift: missing={missing_metadata}, stale={stale_metadata}"
        )
    dcfr_names, pcfr_names = _schedule_axes(root)
    execution_axes = {
        "precision": _axis_values(
            root, "include/poker_eval/solver/pe_solver_config.h",
            "pe_precision_mode_t", "PE_PREC_", "src/solver/domain/registry.c",
            "pe_precision_name"),
        "storage_policy": _axis_values(
            root, "include/poker_eval/solver/pe_storage_policy.h",
            "pe_storage_policy_t", "PE_STORAGE_", "src/solver/domain/storage_policy.c",
            "pe_storage_policy_name"),
        "compute_backend": _axis_values(
            root, "include/poker_eval/solver/pe_solver_config.h",
            "pe_compute_kind_t", "PE_COMPUTE_", "src/solver/domain/registry.c",
            "pe_compute_kind_name"),
    }
    dcfr_variants = [
        {
            "name": f"hs-dcfr-{schedule[2:]}",
            "status": "custom_config_axis_variant",
            "registered_algorithm_tuple": {
                "traversal": "configured_independently",
                "regret": "dcfr",
                "policy": "regret-matching",
                "averaging": "power",
                "dcfr_schedule": schedule,
            },
            "required_configuration": {"dcfr_schedule_horizon": "positive"},
            "quality_validation": metadata["schedule_validation"][schedule],
        }
        for schedule in dcfr_names if schedule in ("hs15", "hs30")
    ]
    return {
        "schema_version": metadata["schema_version"],
        "source_of_registered_tuples": "src/solver/domain/registry.c:k_preset_table",
        "source_of_validation_status": "docs/cfr/research/solver_capability_metadata.json",
        "presets": rows,
        "schedule_axes": {
            "dcfr": [{"name": name, "enum": value} for name, value in dcfr_names.items()],
            "pcfr": [{"name": name, "enum": value} for name, value in pcfr_names.items()],
        },
        "execution_axes": execution_axes,
        "resolver_matrix_file": "solver_resolver_matrix.json",
        "non_preset_variants": dcfr_variants,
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
    parser.add_argument("--root", default=".", help="repository root for schedule headers and name tables")
    parser.add_argument("--check", action="store_true",
                        help="fail if the committed JSON differs from regenerated output")
    args = parser.parse_args()
    root = Path(args.root)
    result = generate(root / args.registry, root / args.metadata, root)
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
