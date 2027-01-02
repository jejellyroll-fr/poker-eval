"""Outcome-blind bounds on blocker feature differences in matched PLO4 pairs."""

import argparse
import hashlib
import json
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

from factorial_identifiability import build_report as audit_fixture, inspect_context, rank
from minimax_json import decode_json_object

FIXTURE_SHA256 = "840720cba3f617bfacd508570b6451ebedabf6c1193ef7c234d0f1879347cdd2"
CLASSES = ("weaker", "tie", "stronger")


def response_bounds(high, low):
    """Bound high-minus-low removed call mass for a shared per-hand call rule."""
    a, b = inspect_context(high), inspect_context(low)
    if a["rank"] != b["rank"] or a["opponent"] != b["opponent"] or a["board"] != b["board"]:
        raise ValueError("bounds require matched rank, board and opponent range")
    total = sum(a["opponent"].values())
    bounds = {kind: [Fraction(0), Fraction(0)] for kind in CLASSES}
    for hand, weight in a["opponent"].items():
        removed_high = bool(set(hand) & set(a["hero"]))
        removed_low = bool(set(hand) & set(b["hero"]))
        coefficient = (int(removed_high) - int(removed_low)) * weight / total
        opponent_rank = rank(hand, a["board"])
        kind = ("weaker" if opponent_rank < a["rank"] else
                "stronger" if opponent_rank > a["rank"] else "tie")
        # A shared call probability for each hand can independently range
        # between zero and one. Overlapping removals cancel exactly.
        bounds[kind][0] += min(Fraction(0), coefficient)
        bounds[kind][1] += max(Fraction(0), coefficient)
    return {kind: {"minimum": str(lo), "maximum": str(hi),
                   "can_differ": lo != 0 or hi != 0}
            for kind, (lo, hi) in bounds.items()}


def build_report(path):
    # This validates all pair identities, the generation and outcome-blind state.
    structural = audit_fixture(path, FIXTURE_SHA256)
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != FIXTURE_SHA256:
        raise ValueError("fixture changed during audit")
    fixture = decode_json_object(raw)
    pairs = defaultdict(dict)
    for context in fixture["contexts"]:
        if context["design_slot"] == "positive_context_slot":
            pairs[context["matched_pair_id"]][context["blocker_variant"]] = context
    results, summary = {}, {}
    for pair_id, variants in sorted(pairs.items()):
        high, low = variants["high_blocker"], variants["low_blocker"]
        bounds = response_bounds(high, low)
        split = high["split"]
        counts = summary.setdefault(split, {"pairs": 0, "weaker_can_differ": 0,
                                          "stronger_can_differ": 0, "tie_can_differ": 0})
        counts["pairs"] += 1
        for kind in CLASSES:
            counts[f"{kind}_can_differ"] += int(bounds[kind]["can_differ"])
        results[pair_id] = {
            "high": high["context_id"], "low": low["context_id"], "split": split,
            "matched_exact_rank": True,
            "shared_unconditioned_call_frequency_can_differ": False,
            "removed_call_mass_difference_bounds": bounds,
        }
    return {
        "schema": "pe-factorial-feature-bounds/v1", "issue": 732,
        "fixture_sha256": FIXTURE_SHA256,
        "rank_oracle_sha256": structural["rank_oracle_sha256"],
        "audit_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "summary": summary, "pairs": results,
        "negative_control_ids": structural["negative_control_ids"],
        "scope": "Outcome-blind feature identifiability for matched single-combo contexts.",
        "limitations": [
            "Bounds allow any shared per-hand call probability in [0,1] at the same history.",
            "Bounds use pre-removal mass and do not measure actual frozen opponent responses.",
            "Equal exact ranks imply equal category strength and within-category rank under a shared board reference.",
            "No native response, policy EV, causal effect or prospective transfer was measured.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build_report(args.fixture)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
