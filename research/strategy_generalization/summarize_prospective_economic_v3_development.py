"""Render deterministic development-only summaries from frozen v3 EV outputs."""

from __future__ import annotations

import csv
import hashlib
import html
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL_PATH = ROOT / "research/strategy_generalization/results/prospective-economic-factorial-protocol-v3.json"
FIXTURE_PATH = ROOT / "research/strategy_generalization/fixtures/prospective-economic-factorial-v3.json"
RESULT_PATH = ROOT / "research/strategy_generalization/results/prospective-economic-factorial-v3-development-evaluation-v1.json"
OUTPUT_DIR = ROOT / "research/strategy_generalization/results/prospective-economic-factorial-v3-development-summary-v1"


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _write_csv(path: Path, fields: list[str], rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _svg(context_rows: list[dict[str, Any]]) -> str:
    actions = ["check", "bet_50", "bet_100"]
    colors = {"check": "#3569a8", "bet_50": "#e28e2c", "bet_100": "#4a9b69"}
    width = 980
    left, right, top, row_height = 220, 40, 48, 28
    scale_width = width - left - right
    rows = len(context_rows) * len(actions)
    bottom = top + rows * row_height + 56
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{bottom}" viewBox="0 0 {width} {bottom}">']
    parts.extend([
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="24" y="28" font-family="sans-serif" font-size="18" font-weight="bold">Development fixed-opponent root EV</text>',
        f'<line x1="{left}" y1="{top - 8}" x2="{left + scale_width}" y2="{top - 8}" stroke="#444"/>',
    ])
    max_ev = 110.0
    for tick in range(0, 111, 20):
        x = left + scale_width * tick / max_ev
        parts.append(f'<line x1="{x:.1f}" y1="{top - 8}" x2="{x:.1f}" y2="{bottom - 42}" stroke="#dddddd"/>')
        parts.append(f'<text x="{x:.1f}" y="{bottom - 20}" text-anchor="middle" font-family="sans-serif" font-size="11">{tick}</text>')
    row_index = 0
    for context in context_rows:
        for action in actions:
            value = float(context["actions"][action]["exact_policy_value_chips"][context["hero_seat"]])
            y = top + row_index * row_height
            width_value = max(0.0, min(scale_width, scale_width * value / max_ev))
            label = f'{context["context_id"]} / {action}'
            parts.append(f'<text x="{left - 8}" y="{y + 15}" text-anchor="end" font-family="sans-serif" font-size="10">{html.escape(label)}</text>')
            parts.append(f'<rect x="{left}" y="{y + 3}" width="{width_value:.2f}" height="18" fill="{colors[action]}"/>')
            parts.append(f'<text x="{left + width_value + 5:.1f}" y="{y + 16}" font-family="sans-serif" font-size="10">{value:.6f}</text>')
            row_index += 1
    parts.append(f'<text x="{left + scale_width / 2:.1f}" y="{bottom - 3}" text-anchor="middle" font-family="sans-serif" font-size="12">Hero policy value (chips)</text>')
    parts.append('</svg>')
    return "\n".join(parts) + "\n"


def build_summary(protocol: dict[str, Any], fixture: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    if protocol.get("execution_status") != "NOT EXECUTED":
        raise ValueError("frozen preregistration status changed")
    fixture_bytes = FIXTURE_PATH.read_bytes()
    protocol_bytes = PROTOCOL_PATH.read_bytes()
    result_bytes = RESULT_PATH.read_bytes()
    if sha256_bytes(fixture_bytes) != result.get("fixture_sha256"):
        raise ValueError("development outcomes reference different fixture bytes")
    if sha256_bytes(protocol_bytes) != result.get("protocol_sha256"):
        raise ValueError("development outcomes reference different protocol bytes")
    if result.get("development_only") is not True or result.get("context_count") != 5:
        raise ValueError("result is not the frozen five-context development run")
    if result.get("validation_outcome_artifacts_read_or_evaluated") is not False or \
            result.get("final_test_outcome_artifacts_read_or_evaluated") is not False:
        raise ValueError("held-out outcome artifact flag is not false")
    rows = result.get("results")
    development = [context for context in fixture["contexts"]
                   if context.get("split") == "development"]
    if [row.get("context_id") for row in rows] != [row["context_id"] for row in development]:
        raise ValueError("result context order differs from frozen development fixture")
    actions = ["check", "bet_50", "bet_100"]
    detail_rows: list[dict[str, Any]] = []
    for row in rows:
        for action in actions:
            item = row["actions"][action]
            ledger = item["combo_ledger"]
            expected = sum(
                float(combo["hero_range_weight"]) * float(combo["conditional_ev_chips"])
                for combo in ledger if combo["conditional_ev_chips"] is not None
            ) / sum(float(combo["hero_range_weight"]) for combo in ledger
                    if combo["conditional_ev_chips"] is not None)
            hero_ev = float(item["exact_policy_value_chips"][row["hero_seat"]])
            if abs(hero_ev - expected) > 1e-10:
                raise ValueError(f"combo ledger does not reproduce policy EV: {row['context_id']} {action}")
            if float(item["independent_oracle_max_abs_delta_chips"]) > 1e-10:
                raise ValueError(f"independent fixed-opponent oracle mismatch: {row['context_id']} {action}")
            compatible_mass = sum(float(combo["joint_compatible_mass"]) for combo in ledger)
            call_mass = sum(
                float(combo["joint_compatible_mass"]) *
                float(combo["opponent_response_probabilities"].get("call", 0.0))
                for combo in ledger
            )
            detail_rows.append({
                "context_id": row["context_id"],
                "split": row["split"],
                "coverage_expectation": next(c["coverage_expectation"] for c in development
                                              if c["context_id"] == row["context_id"]),
                "action_label": action,
                "action_id": item["action_id"],
                "hero_ev_chips": f"{hero_ev:.12f}",
                "compatible_joint_mass": f"{compatible_mass:.12f}",
                "compatible_call_mass": f"{call_mass:.12f}",
                "call_probability": (f"{call_mass / compatible_mass:.12f}"
                                     if compatible_mass > 0 else ""),
                "nashconv_chips": f"{sum(map(float, item['br_gap_chips'])):.12f}",
                "independent_oracle_max_abs_delta_chips":
                    f"{float(item['independent_oracle_max_abs_delta_chips']):.12g}",
            })

    by_id = {row["context_id"]: row for row in rows}
    matched_rows: list[dict[str, Any]] = []
    for pair in fixture["matched_pairs"]:
        if pair["split"] != "development":
            continue
        high = by_id[pair["high_removal_context_id"]]
        low = by_id[pair["low_removal_context_id"]]
        for action in actions:
            high_item = high["actions"][action]
            low_item = low["actions"][action]
            high_ev = float(high_item["exact_policy_value_chips"][high["hero_seat"]])
            low_ev = float(low_item["exact_policy_value_chips"][low["hero_seat"]])
            high_mass = sum(float(x["joint_compatible_mass"]) for x in high_item["combo_ledger"])
            low_mass = sum(float(x["joint_compatible_mass"]) for x in low_item["combo_ledger"])
            matched_rows.append({
                "family_id": pair["family_id"],
                "action_label": action,
                "high_removal_ev_chips": f"{high_ev:.12f}",
                "low_removal_ev_chips": f"{low_ev:.12f}",
                "high_minus_low_ev_chips": f"{high_ev - low_ev:.12g}",
                "high_removal_eligible_mass": f"{high_mass:.12f}",
                "low_removal_eligible_mass": f"{low_mass:.12f}",
                "high_minus_low_eligible_mass": f"{high_mass - low_mass:.12f}",
            })
    fixture_by_id = {context["context_id"]: context for context in development}
    policy_rows: list[dict[str, Any]] = []
    for row in rows:
        context = fixture_by_id[row["context_id"]]
        if context["coverage_expectation"] != "positive":
            continue
        hero_cards = [context["hero_hand"][index:index + 2] for index in range(0, 8, 2)]
        side_blocker_count = sum(
            card[0] == context["target_blocker_rank"] for card in hero_cards[2:]
        )
        policy_actions = {
            "strength_only": "bet_50",
            "blocker_blind": "bet_50",
            "blocker_aware": "bet_50" if side_blocker_count >= 1 else "check",
            "all_check_reference": "check",
        }
        for policy, action in policy_actions.items():
            item = row["actions"][action]
            policy_rows.append({
                "context_id": row["context_id"],
                "family_id": context["family_id"],
                "policy": policy,
                "action_id": item["action_id"],
                "target_rank_side_card_count": side_blocker_count,
                "hero_ev_chips": f"{float(item['exact_policy_value_chips'][row['hero_seat']]):.12f}",
            })
    baseline_values = [float(row["hero_ev_chips"]) for row in policy_rows
                       if row["policy"] == "strength_only"]
    baseline_mean = sum(baseline_values) / len(baseline_values)
    policy_summary_rows = []
    for policy in ("strength_only", "blocker_blind", "blocker_aware", "all_check_reference"):
        values = [float(row["hero_ev_chips"]) for row in policy_rows if row["policy"] == policy]
        mean = sum(values) / len(values)
        policy_summary_rows.append({
            "policy": policy,
            "positive_context_count": len(values),
            "equal_context_weighted_mean_ev_chips": f"{mean:.12f}",
            "delta_vs_strength_only_chips": f"{mean - baseline_mean:.12f}",
        })
    return {
        "detail_rows": detail_rows,
        "matched_rows": matched_rows,
        "policy_rows": policy_rows,
        "policy_summary_rows": policy_summary_rows,
        "protocol_sha256": sha256_bytes(protocol_bytes),
        "fixture_sha256": sha256_bytes(fixture_bytes),
        "evaluation_result_sha256": sha256_bytes(result_bytes),
    }


def render() -> dict[str, Any]:
    protocol = json.loads(PROTOCOL_PATH.read_text(encoding="utf-8"))
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    result = json.loads(RESULT_PATH.read_text(encoding="utf-8"))
    summary = build_summary(protocol, fixture, result)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    detail_fields = list(summary["detail_rows"][0])
    matched_fields = list(summary["matched_rows"][0])
    detail_path = OUTPUT_DIR / "context-action-ev.csv"
    matched_path = OUTPUT_DIR / "matched-blocker-contrasts.csv"
    policy_path = OUTPUT_DIR / "candidate-policy-economics.csv"
    policy_summary_path = OUTPUT_DIR / "candidate-policy-summary.csv"
    svg_path = OUTPUT_DIR / "development-action-ev.svg"
    markdown_path = OUTPUT_DIR / "development-summary.md"
    _write_csv(detail_path, detail_fields, summary["detail_rows"])
    _write_csv(matched_path, matched_fields, summary["matched_rows"])
    _write_csv(policy_path, list(summary["policy_rows"][0]), summary["policy_rows"])
    _write_csv(policy_summary_path, list(summary["policy_summary_rows"][0]),
               summary["policy_summary_rows"])
    svg_path.write_text(_svg(result["results"]), encoding="utf-8")
    markdown = [
        "# Development-only blocker factorial v3 results", "",
        f"Protocol SHA-256: `{summary['protocol_sha256']}`",
        f"Fixture SHA-256: `{summary['fixture_sha256']}`",
        f"Evaluation result SHA-256: `{summary['evaluation_result_sha256']}`", "",
        ("Five development contexts and fifteen pure root-action evaluations were executed. "
         "Validation and final-test outcome artifacts were not read or evaluated. No candidate "
         "mixture or winner was selected."), "",
        "## Matched development contrasts", "",
        ("All contrasts are descriptive and uninformative about blocker effects (see Interpretation). "
         "The two development board families share the same degenerate structure and give the same "
         "EVs, so they are not independent evidence. No inference is supported."), "",
        "| Board family | Action | High-removal EV | Low-removal EV | High − low | Eligible mass high | Eligible mass low |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for row in summary["matched_rows"]:
        markdown.append(
            f"| {row['family_id']} | {row['action_label']} | {row['high_removal_ev_chips']} | "
            f"{row['low_removal_ev_chips']} | {row['high_minus_low_ev_chips']} | "
            f"{row['high_removal_eligible_mass']} | {row['low_removal_eligible_mass']} |"
        )
    markdown.extend([
        "", "## Frozen policy procedure on development contexts", "",
        ("These equal-context-weighted descriptive means apply the protocol's frozen action rules. "
         "The blocker-aware rule bets 50% pot when an eligible hero has at least one target-rank "
         "side card and checks otherwise. No mixture is fit and no winner is selected."), "",
        "| Policy | Mean EV (chips) | Delta vs strength-only (chips) |",
        "|---|---:|---:|",
    ])
    for row in summary["policy_summary_rows"]:
        markdown.append(
            f"| {row['policy']} | {row['equal_context_weighted_mean_ev_chips']} | "
            f"{row['delta_vs_strength_only_chips']} |"
        )
    markdown.extend([
        "", "## Interpretation", "",
        ("**This design cannot detect a blocker effect, so these contrasts are evidence neither for "
         "nor against one.** In all four positive development contexts the hero range is a single "
         "combo, which the native opponent solve knows, and it wins the showdown against every "
         "compatible opponent combo (quads). In the committed native profiles every compatible "
         "opponent combo plays the same strategy. Averaging over fewer or more of them therefore "
         "gives the same response and the same showdown value: the high- and low-removal EVs agree "
         "by construction (differences are at floating-point roundoff), although compatible eligible "
         "joint mass differs."), "",
        ("All 12 positive fixture contexts, including validation and final test, have this "
         "single-combo, always-winning structure. That is a property of the frozen fixture; no "
         "validation or final-test outcome was evaluated, and running those splits could not answer "
         "the question. A blocker test needs a new protocol generation with multi-combo hero ranges, "
         "opponent holdings that beat some of them, and fresh test contexts."), "",
        ("Check has higher hero EV than either bet size on both positive pairs, by less than the "
         "profiles' NashConv (about 0.72 chips). The blocker-aware delta above is only that "
         "check-versus-bet difference on the contexts where the rule checks, not a blocker value. "
         "The negative control is reported as a selector check, not as a blocker-positive case."), "",
        ("All certification results are bounded by 100-iteration native profiles and a 64-iteration "
         "candidate certificate budget. This is not a profitability or population-generalization result."), "",
        ("See `context-action-ev.csv`, `matched-blocker-contrasts.csv`, `candidate-policy-economics.csv`, "
         "`candidate-policy-summary.csv`, and `development-action-ev.svg` for deterministic outputs."), "",
    ])
    markdown_path.write_text("\n".join(markdown), encoding="utf-8")
    output_paths = [detail_path, matched_path, policy_path, policy_summary_path,
                    markdown_path, svg_path]
    manifest = {
        "schema": "pe-555-prospective-economic-factorial-v3-development-summary/v1",
        "protocol_sha256": summary["protocol_sha256"],
        "fixture_sha256": summary["fixture_sha256"],
        "evaluation_result_sha256": summary["evaluation_result_sha256"],
        "summary_source_sha256": sha256_bytes(Path(__file__).read_bytes()),
        "outputs": {path.name: sha256_bytes(path.read_bytes()) for path in output_paths},
        "context_count": 5,
        "action_evaluation_count": len(summary["detail_rows"]),
        "heldout_outcome_artifacts_read_or_evaluated": False,
    }
    manifest_path = OUTPUT_DIR / "summary-manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                             encoding="utf-8")
    return manifest


if __name__ == "__main__":
    render()
