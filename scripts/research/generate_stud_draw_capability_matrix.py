#!/usr/bin/env python3
"""Generate the Stud and Draw capability matrix for issue #534.

Sources:
  - docs/cfr/research/stud_draw_variant_metadata.json (variant, lane facts)
  - docs/cfr/research/stud_draw_street_gates.json (per-street gates)
  - src/equity/enumerate.c (game parameter table)
  - tests/CMakeLists.txt and .github/workflows (registered evidence)

Outputs:
  - docs/cfr/research/stud_draw_capability_matrix.json
  - docs/cfr/research/stud_draw_capability_matrix.md

Use --check to fail when either output is stale, an evidence path is missing
or unregistered, an enum is unknown, or a status is outside the vocabulary.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

REQUIRED_VARIANT_FIELDS = (
    "players",
    "deck",
    "final_cards",
    "final_uses",
    "betting_rules",
    "legal_actions",
    "exposed_cards",
    "hidden_cards",
    "discard_visibility",
    "replacement_rules",
    "dead_card_rules",
    "chance_distribution",
    "payoff_rules",
    "abstraction",
    "solver_algorithm",
    "exact_br_support",
    "empirical_br_support",
    "resource_limits",
    "limitations",
)

GAME_PARAM = re.compile(
    r"\{\s*(game_[a-z0-9_]+)\s*,\s*(-?\d+)\s*,\s*(-?\d+)\s*,\s*"
    r"(-?\d+)\s*,\s*(\d)\s*,\s*(\d)\s*,\s*LOW_QUALIFIER_([A-Z0-9_]+)\s*,\s*"
    r'"([^"]+)"\s*\}'
)


def fail(message: str) -> None:
    print(f"error: {message}", file=__import__("sys").stderr)
    raise SystemExit(1)


def parse_game_params(path: Path) -> dict[str, dict]:
    source = path.read_text(encoding="utf-8")
    params: dict[str, dict] = {}
    for match in GAME_PARAM.finditer(source):
        enum, min_pocket, max_pocket, max_board, low, high, qualifier, name = (
            match.group(1),
            int(match.group(2)),
            int(match.group(3)),
            int(match.group(4)),
            int(match.group(5)),
            int(match.group(6)),
            match.group(7),
            match.group(8),
        )
        params[enum] = {
            "min_pocket": min_pocket,
            "max_pocket": max_pocket,
            "max_board": max_board,
            "has_low": bool(low),
            "has_high": bool(high),
            "low_qualifier": qualifier,
            "name": name,
        }
    if not params:
        fail(f"no game parameter rows found in {path}")
    return params


def cmake_entries(root: Path) -> str:
    lines: list[str] = []
    for path in root.rglob("CMakeLists.txt"):
        if "tests/unity" in path.as_posix() or "build" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for line in text.splitlines():
            lines.append(line.split("#", 1)[0])
    return "\n".join(lines)


def workflow_text(root: Path) -> str:
    workflows = root / ".github" / "workflows"
    if not workflows.is_dir():
        return ""
    return "\n".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in sorted(workflows.glob("*.yml"))
    )


def check_evidence(root: Path, entries: str, workflows: str, evidence: list[str],
                   status: str, label: str) -> None:
    if status != "unsupported" and not evidence:
        fail(f"{label}: status {status} needs evidence")
    for item in evidence:
        path = root / item
        if not path.is_file():
            fail(f"{label}: evidence file {item} does not exist")
        if item.startswith("tests/") and item.endswith(".c"):
            name = Path(item).stem
            if not re.search(r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])",
                             entries):
                fail(f"{label}: test {item} is not named by any CMakeLists.txt")
        elif item.startswith("tests/") and item.endswith(".py"):
            name = Path(item).name
            if name not in workflows:
                fail(f"{label}: python test {item} is not run by a workflow")


def validate_status(status: str, vocabulary: list[str], label: str) -> None:
    if status not in vocabulary:
        fail(f"{label}: unknown status {status!r}")


def build_outputs(root: Path, metadata_path: Path, gates_path: Path) -> tuple[dict, str]:
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    gates = json.loads(gates_path.read_text(encoding="utf-8"))
    vocabulary = metadata["status_vocabulary"]
    if len(set(vocabulary)) != len(vocabulary):
        fail("status_vocabulary has a duplicate entry")
    if vocabulary != gates.get("status_vocabulary"):
        fail("metadata and street-gate status vocabularies differ")
    meanings = metadata["status_meaning"]
    if set(meanings) != set(vocabulary):
        fail("status_meaning does not match status_vocabulary")

    params = parse_game_params(root / "src/equity/enumerate.c")
    entries = cmake_entries(root)
    workflows = workflow_text(root)

    gate_games: dict[str, dict] = {}
    evidence_path = re.compile(
        r"(?:tests|src|include|docs|scripts|benchmarks)/[A-Za-z0-9_./-]+\."
        r"(?:c|h|py|cmake|json|md|sh)"
    )
    for game in gates["games"]:
        gate_games[game["id"]] = game
        for gate in game["gates"]:
            validate_status(gate["status"], vocabulary, f"gate {gate['id']}")
            for item in sorted(set(evidence_path.findall(gate.get("evidence", "")))):
                if not (root / item).is_file():
                    fail(f"gate {gate['id']}: evidence file {item} does not exist")
                if item.startswith("tests/") and item.endswith(".c"):
                    name = Path(item).stem
                    if not re.search(
                            r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])",
                            entries):
                        fail(f"gate {gate['id']}: test {item} is not named by any "
                             "CMakeLists.txt")

    lanes: list[dict] = []
    lane_ids: set[str] = set()
    for lane in metadata["lanes"]:
        if lane["id"] in lane_ids:
            fail(f"duplicate lane id {lane['id']}")
        lane_ids.add(lane["id"])
        validate_status(lane["status"], vocabulary, f"lane {lane['id']}")
        check_evidence(root, entries, workflows, lane.get("evidence", []),
                       lane["status"], f"lane {lane['id']}")
        for variant_id in lane.get("variants", []):
            if variant_id not in {v["id"] for v in metadata["variants"]}:
                fail(f"lane {lane['id']} names unknown variant {variant_id}")
        lanes.append(lane)

    defaults = metadata["family_defaults"]
    variants_out: list[dict] = []
    seen_ids: set[str] = set()
    gate_ids_used: set[str] = set()
    lane_status_counts: dict[str, int] = {status: 0 for status in vocabulary}
    family_counts: dict[str, int] = {}

    for variant in metadata["variants"]:
        variant_id = variant["id"]
        if variant_id in seen_ids:
            fail(f"duplicate variant id {variant_id}")
        seen_ids.add(variant_id)
        family = variant["family"]
        if family not in defaults:
            fail(f"{variant_id}: unknown family {family!r}")
        merged = dict(defaults[family])
        merged.update({key: value for key, value in variant.items()
                       if key not in ("id", "name", "enum", "family", "street_gate_id",
                                      "lanes", "hand_size")})
        if "hand_size" in variant:
            merged["final_cards"] = variant["hand_size"]
            merged["final_uses"] = variant["hand_size"]
        for field in REQUIRED_VARIANT_FIELDS:
            if field not in merged:
                fail(f"{variant_id}: missing field {field}")
            value = merged[field]
            if value in ("", None) or value == [] or value == {}:
                fail(f"{variant_id}: empty field {field}")
        for field in ("exact_br_support", "empirical_br_support"):
            validate_status(merged[field]["status"], vocabulary,
                            f"{variant_id}.{field}")
            if not merged[field].get("detail"):
                fail(f"{variant_id}.{field}: missing detail")

        enum = variant.get("enum")
        if enum is not None:
            if enum not in params:
                fail(f"{variant_id}: enum {enum} is not in src/equity/enumerate.c")
            if merged["final_cards"] != params[enum]["max_pocket"]:
                fail(f"{variant_id}: final_cards {merged['final_cards']} differs from "
                     f"{enum} max_pocket {params[enum]['max_pocket']}")

        variant_lanes: dict[str, dict] = {}
        for lane_name, lane in variant.get("lanes", {}).items():
            validate_status(lane["status"], vocabulary,
                            f"{variant_id}.lanes.{lane_name}")
            check_evidence(root, entries, workflows, lane.get("evidence", []),
                           lane["status"], f"{variant_id}.lanes.{lane_name}")
            lane_status_counts[lane["status"]] += 1
            variant_lanes[lane_name] = lane

        gates_out: list[dict] = []
        gate_id = variant.get("street_gate_id")
        if gate_id is not None:
            if gate_id not in gate_games:
                fail(f"{variant_id}: street_gate_id {gate_id} is not in the gate JSON")
            if gate_id in gate_ids_used:
                fail(f"{variant_id}: street_gate_id {gate_id} was already used")
            gate_ids_used.add(gate_id)
            for gate in gate_games[gate_id]["gates"]:
                gates_out.append({
                    "id": gate["id"],
                    "status": gate["status"],
                    "evidence": gate.get("evidence", ""),
                })
            streets = gate_games[gate_id]["streets"]
            for row in streets:
                if row["hidden"] + row["visible"] != row["dealt"]:
                    fail(f"{variant_id}: street row {row['street']} hides and shows "
                         f"a different count than it deals")


        family_counts[family] = family_counts.get(family, 0) + 1
        variants_out.append({
            "id": variant_id,
            "name": variant["name"],
            "enum": enum,
            "family": family,
            "street_gate_id": gate_id,
            "street_gate_rows": len(gate_games[gate_id]["streets"]) if gate_id else 0,
            "merged_from_family_defaults": sorted(
                field for field in REQUIRED_VARIANT_FIELDS if field in defaults[family]
                and field not in variant
            ),
            "lanes": variant_lanes,
            "gates": gates_out,
            **{field: merged[field] for field in REQUIRED_VARIANT_FIELDS},
        })

    missing_gate_games = sorted(set(gate_games) - gate_ids_used)
    if missing_gate_games:
        fail(f"gate games without a variant: {missing_gate_games}")

    gate_status_counts: dict[str, int] = {status: 0 for status in vocabulary}
    for game in gates["games"]:
        for gate in game["gates"]:
            gate_status_counts[gate["status"]] = gate_status_counts.get(gate["status"], 0) + 1

    exact_br_status_counts: dict[str, int] = {status: 0 for status in vocabulary}
    for variant in variants_out:
        status = variant["exact_br_support"]["status"]
        exact_br_status_counts[status] += 1

    result = {
        "schema_version": metadata["schema_version"],
        "issue": metadata["issue"],
        "title": "Stud and Draw solver capability and independent oracle matrix",
        "status_vocabulary": vocabulary,
        "status_meaning": meanings,
        "status_rule": "a failed row is a test that disagrees with its independent "
                       "reference; such a test fails CI instead of passing silently",
        "sources": {
            "variant_metadata": metadata_path.relative_to(root).as_posix(),
            "street_gates": gates_path.relative_to(root).as_posix(),
            "game_parameters": "src/equity/enumerate.c",
            "generator": "scripts/research/generate_stud_draw_capability_matrix.py",
        },
        "summary": {
            "variants": len(variants_out),
            "by_family": dict(sorted(family_counts.items())),
            "variant_lane_statuses": lane_status_counts,
            "street_gate_statuses": gate_status_counts,
            "exact_br_support_statuses": exact_br_status_counts,
            "lanes": {status: sum(1 for lane in lanes if lane["status"] == status)
                      for status in vocabulary},
        },
        "lanes": lanes,
        "variants": variants_out,
    }
    return result, render_markdown(result, gates)


def render_markdown(result: dict, gates: dict) -> str:
    out: list[str] = []
    out.append("# Stud and Draw solver capability matrix")
    out.append("")
    out.append("Issue: #534. Generated from the variant metadata, the per-street")
    out.append("gates and the game parameter table. Do not edit by hand.")
    out.append("")
    out.append("- Source data: `docs/cfr/research/stud_draw_variant_metadata.json`")
    out.append("- Per-street gates: `docs/cfr/research/stud_draw_street_gates.json` and")
    out.append("  `docs/cfr/research/stud_draw_street_gates.md`")
    out.append("- Regenerate: `python3 scripts/research/generate_stud_draw_capability_matrix.py`")
    out.append("- Stale check: `python3 scripts/research/generate_stud_draw_capability_matrix.py --check`")
    out.append("")
    out.append("## Status vocabulary")
    out.append("")
    out.append("| Status | Meaning |")
    out.append("| --- | --- |")
    for status in result["status_vocabulary"]:
        out.append(f"| `{status}` | {result['status_meaning'][status]} |")
    out.append("")
    out.append("A `tested` row has an independent reference in the repository and runs in")
    out.append("CI. `supported_not_certified` means code exists but no independent reference")
    out.append("checks it. `unsupported` means no code path exists. `failed` means a test")
    out.append("checks the row and disagrees; that test fails CI.")
    out.append("")
    summary = result["summary"]
    out.append("## Summary")
    out.append("")
    out.append(f"- Variants: {summary['variants']} "
               f"({', '.join(f'{key} {value}' for key, value in summary['by_family'].items())})")
    out.append("- Variant lane statuses: "
               + ", ".join(f"{key} {value}" for key, value in summary["variant_lane_statuses"].items()))
    out.append("- Street gate statuses: "
               + ", ".join(f"{key} {value}" for key, value in summary["street_gate_statuses"].items()))
    out.append("- Exact best-response statuses: "
               + ", ".join(f"{key} {value}" for key, value in summary["exact_br_support_statuses"].items()))
    out.append("- Top-level lane statuses: "
               + ", ".join(f"{key} {value}" for key, value in summary["lanes"].items()))
    out.append("")
    out.append("## Lanes")
    out.append("")
    out.append("| Lane | Status | Scope | Variants | Limits |")
    out.append("| --- | --- | --- | --- | --- |")
    for lane in result["lanes"]:
        variants = ", ".join(lane["variants"]) if lane["variants"] else "-"
        out.append(f"| {lane['name']} (`{lane['id']}`) | {lane['status']} | "
                   f"{lane['scope']} | {variants} | {lane['limitations']} |")
    out.append("")
    out.append("## Variants")
    out.append("")
    out.append("| Variant | Enum | Family | Players | Cards | Street engine | Showdown | Solver | Exact BR | Empirical BR |")
    out.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for variant in result["variants"]:
        players = f"{variant['players']['min']}-{variant['players']['max']}"
        lanes = variant["lanes"]
        enum_text = f"`{variant['enum']}`" if variant["enum"] else "none"
        out.append(
            f"| {variant['name']} (`{variant['id']}`) | {enum_text} | "
            f"{variant['family']} | {players} | {variant['final_cards']} | "
            f"{lanes.get('street_engine', {}).get('status', 'unsupported')} | "
            f"{lanes.get('showdown', {}).get('status', 'unsupported')} | "
            f"{lanes.get('solver', {}).get('status', 'unsupported')} | "
            f"{variant['exact_br_support']['status']} | "
            f"{variant['empirical_br_support']['status']} |"
        )
    out.append("")
    out.append("## Per-variant record")
    out.append("")
    for variant in result["variants"]:
        enum_text = f"`{variant['enum']}`" if variant["enum"] else "none"
        out.append(f"### {variant['name']}")
        out.append("")
        out.append(f"- id: `{variant['id']}`, enum: {enum_text}, "
                   f"family: {variant['family']}")
        out.append(f"- players: {variant['players']['min']}-{variant['players']['max']}; "
                   f"deck: {variant['deck']['cards']} cards, joker "
                   f"{'yes' if variant['deck']['joker'] else 'no'}; "
                   f"final hand: {variant['final_cards']} cards, best {variant['final_uses']}")
        out.append(f"- betting rules: {variant['betting_rules']}")
        out.append(f"- legal actions: {variant['legal_actions']}")
        out.append(f"- exposed cards: {variant['exposed_cards']}")
        out.append(f"- hidden cards: {variant['hidden_cards']}")
        out.append(f"- discard visibility: {variant['discard_visibility']}")
        out.append(f"- replacement rules: {variant['replacement_rules']}")
        out.append(f"- dead-card rules: {variant['dead_card_rules']}")
        out.append(f"- chance distribution: {variant['chance_distribution']}")
        out.append(f"- payoff rules: {variant['payoff_rules']}")
        out.append(f"- abstraction: {variant['abstraction']}")
        out.append(f"- solver algorithm: {variant['solver_algorithm']}")
        out.append(f"- exact best-response support: {variant['exact_br_support']['status']} "
                   f"({variant['exact_br_support']['detail']})")
        out.append(f"- empirical best-response support: {variant['empirical_br_support']['status']} "
                   f"({variant['empirical_br_support']['detail']})")
        out.append(f"- resource limits: {variant['resource_limits']}")
        out.append("- limits: " + "; ".join(variant["limitations"]))
        if variant["gates"]:
            out.append("- per-street gates: " + ", ".join(
                f"`{gate['id']}` {gate['status']}" for gate in variant["gates"]))
        out.append("- lane evidence: " + "; ".join(
            f"{name} {lane['status']} ({', '.join(lane.get('evidence', [])) or 'no code'})"
            for name, lane in variant["lanes"].items()))
        out.append("")
    out.append("## Reading the table")
    out.append("")
    out.append("Only the nine gated variants have per-street gates today: 7-card Stud")
    out.append("High, Stud Hi/Lo 8-or-better, Stud Hi/Lo no qualifier, Razz, Badugi,")
    out.append("2-7 Triple Draw, A-5 Triple Draw, 2-7 Single Draw and 5-card Draw High.")
    out.append("Their gates are listed in")
    out.append("`stud_draw_street_gates.md`, with the unsupported rows explicit. The other")
    out.append("variants list the evaluator or adapter they have, or none. An independent")
    out.append("exact heads-up oracle covers the finite Stud river games (7-card Stud")
    out.append("high, Stud Hi/Lo 8-or-better, Stud Hi/Lo no qualifier and Razz, with")
    out.append("known hands) and the one-draw")
    out.append("games (Badugi, 2-7 triple draw, 2-7 single draw, 5-card draw high")
    out.append("and A-5 triple draw)")
    out.append("without betting, including several starting hands, tied showdowns")
    out.append("and discard sizes from zero to the hand size (exact walk up to four cards;")
    out.append("the five-card discard checks the exact count and a deterministic sample);")
    out.append("it does not certify a full-street Stud/Draw solver or a multi-round draw")
    out.append("equilibrium. A separate")
    out.append("independent chance test walks three seats over three draw rounds (one")
    out.append("round for single draw games) with blocked hands; it does not solve a")
    out.append("multi-round game.")
    out.append("")
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",
                        default=str(Path(__file__).resolve().parents[2]))
    parser.add_argument("--metadata",
                        default="docs/cfr/research/stud_draw_variant_metadata.json")
    parser.add_argument("--gates",
                        default="docs/cfr/research/stud_draw_street_gates.json")
    parser.add_argument("--output-json",
                        default="docs/cfr/research/stud_draw_capability_matrix.json")
    parser.add_argument("--output-md",
                        default="docs/cfr/research/stud_draw_capability_matrix.md")
    parser.add_argument("--check", action="store_true",
                        help="fail when an output file differs or a source is invalid")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    metadata_path = (root / args.metadata).resolve()
    gates_path = (root / args.gates).resolve()
    output_json = root / args.output_json
    output_md = root / args.output_md
    result, markdown = build_outputs(root, metadata_path, gates_path)
    serialized = json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if args.check:
        for path, expected in ((output_json, serialized), (output_md, markdown)):
            if not path.is_file() or path.read_text(encoding="utf-8") != expected:
                fail(f"{path.relative_to(root)} is stale; regenerate it with this script")
        print("stud/draw capability matrix is up to date")
        return 0
    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(serialized, encoding="utf-8")
    output_md.write_text(markdown, encoding="utf-8")
    print(f"wrote {output_json.relative_to(root)} and {output_md.relative_to(root)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
