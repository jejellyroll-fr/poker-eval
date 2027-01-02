#!/usr/bin/env python3
"""Outcome-blind structural audit of matched PLO4 blocker pairs."""
import argparse
import hashlib
import json
import math
from collections import defaultdict
from fractions import Fraction
from functools import lru_cache
from itertools import permutations
from pathlib import Path

from independent_plo4_oracle import plo4_rank
from minimax_json import decode_json_object

DECK = {r + s for r in "23456789TJQKA" for s in "cdhs"}
SUIT_PERMUTATIONS = tuple(dict(zip("cdhs", suits)) for suits in permutations("cdhs"))


def cards(text, count):
    if not isinstance(text, str) or len(text) != 2 * count:
        raise ValueError("invalid card count")
    result = tuple(text[i:i+2] for i in range(0, len(text), 2))
    if len(set(result)) != count or not set(result) <= DECK:
        raise ValueError("invalid or duplicate cards")
    return result


@lru_cache(maxsize=16384)
def rank(hand, board):
    return plo4_rank(hand, board)


def parse_range(rows, board):
    if not isinstance(rows, list) or not rows:
        raise ValueError("empty range")
    result = {}
    for row in rows:
        hand = tuple(sorted(cards(row["hand"], 4)))
        weight = Fraction(row["weight"])
        if set(hand) & set(board) or hand in result or weight < 0:
            raise ValueError("invalid range hand or weight")
        result[hand] = weight
    if sum(result.values()) <= 0:
        raise ValueError("range has no positive mass")
    return result


def finite_measurement(value, label):
    if type(value) not in (int, float):
        raise ValueError(f"{label} must be a finite number")
    try:
        value = float(value)
    except OverflowError as error:
        raise ValueError(f"{label} must be a finite number") from error
    if not math.isfinite(value):
        raise ValueError(f"{label} must be a finite number")
    return value


def inspect_context(context):
    board = cards(context["board"], 5)
    hero = tuple(sorted(cards(context["hero_hand"], 4)))
    if set(hero) & set(board):
        raise ValueError("hero overlaps board")
    seat = context["hero_seat"]
    if type(seat) is not int or seat not in (0, 1):
        raise ValueError("invalid seat")
    hero_range = parse_range(context[f"range{seat}_rows"], board)
    if {h: w for h, w in hero_range.items() if w} != {hero: Fraction(1)}:
        raise ValueError("audit requires a single unit-weight hero combo")
    opponent = parse_range(context[f"range{1-seat}_rows"], board)
    hero_rank = rank(hero, board)
    if tuple(context["hero_rank"]) != hero_rank:
        raise ValueError("independent hero rank differs")
    total = sum(opponent.values())
    removed = {key: Fraction(0) for key in ("hero_wins", "tie", "hero_loses")}
    compatible = dict(removed)
    distribution = {}
    for hand, weight in opponent.items():
        opponent_rank = rank(hand, board)
        relation = "hero_wins" if hero_rank > opponent_rank else "hero_loses" if hero_rank < opponent_rank else "tie"
        if set(hero) & set(hand):
            removed[relation] += weight
        else:
            compatible[relation] += weight
            if weight:
                distribution[hand] = weight
    mass = sum(compatible.values())
    if not mass:
        raise ValueError("no compatible opponent mass")
    if abs(float(mass) - finite_measurement(context["compatible_opponent_mass"],
                                           "compatible opponent mass")) > 1e-9:
        raise ValueError("compatible mass differs")
    if (context.get("raw_removed_range_mass") is not None
            and abs(float(sum(removed.values()) / total) - finite_measurement(
                context["raw_removed_range_mass"], "raw removed range mass")) > 1e-9):
        raise ValueError("removed mass differs")
    return {"board": board, "hero": hero, "rank": hero_rank, "opponent": opponent,
            "distribution": {h: w / mass for h, w in distribution.items()},
            "summary": {"compatible_mass": str(mass), "removed_mass": str(total - mass),
                        "removed_fraction": str((total - mass) / total),
                        "removed_by_showdown_class": {k: str(v) for k, v in removed.items()},
                        "compatible_by_showdown_class": {k: str(v) for k, v in compatible.items()},
                        "conditional_showdown_probabilities": {k: str(v / mass) for k, v in compatible.items()}}}


def compare_pair(high, low):
    a, b = inspect_context(high), inspect_context(low)
    for field in ("split", "stratum", "board_family_id", "matched_pair_id", "board", "hero_seat", "first_to_act", "pot", "stack",
                  "invested", "action_history_identity", "semantic_action_scope"):
        if high[field] != low[field]:
            raise ValueError(f"unmatched pair field: {field}")
    if a["rank"] != b["rank"] or a["opponent"] != b["opponent"]:
        raise ValueError("pair must match exact made rank and unconditioned opponent range")
    if a["hero"] == b["hero"]:
        raise ValueError("pair has identical hero hands")
    if Fraction(a["summary"]["removed_fraction"]) <= Fraction(b["summary"]["removed_fraction"]):
        raise ValueError("high blocker must remove strictly more raw mass")
    da, db = a["distribution"], b["distribution"]
    tv = sum(abs(da.get(h, 0) - db.get(h, 0)) for h in set(da) | set(db)) / 2
    ca = {k: Fraction(v) for k, v in a["summary"]["conditional_showdown_probabilities"].items()}
    cb = {k: Fraction(v) for k, v in b["summary"]["conditional_showdown_probabilities"].items()}
    class_tv = sum(abs(ca[k] - cb[k]) for k in ca) / 2
    return {"high_context": high["context_id"], "low_context": low["context_id"],
            "high": a["summary"], "low": b["summary"],
            "conditional_combo_total_variation": str(tv), "conditional_showdown_class_total_variation": str(class_tv),
            "shared_response_probability_difference_upper_bound": str(tv),
            "structural_response_potential": tv > 0,
            "native_response_and_action_mapping": "NOT CHECKED",
            "causal_blocker_effect": "UNIDENTIFIED WITHOUT MATCHED RESPONSE EVIDENCE"}



def validate_coverage(contexts, counts):
    """Check declared materialized coverage and keep board families in one split."""
    splits = {"development", "validation", "final_test"}
    slots = {"positive_context_slot", "negative_abstention_control_slot"}
    coverage = {(split, slot): 0 for split in splits for slot in slots}
    families = {}
    positive_families = set()
    for context in contexts:
        split, slot = context["split"], context["design_slot"]
        family = context["board_family_id"]
        if (split, slot) not in coverage or not isinstance(family, str) or not family:
            raise ValueError("invalid coverage identity")
        if family in families and families[family] != split:
            raise ValueError("board family overlaps splits")
        families[family] = split
        coverage[split, slot] += 1
        if slot == "positive_context_slot":
            positive_families.add(family)
    if not all(coverage.values()):
        raise ValueError("every split requires positive contexts and abstention controls")
    expected = {
        "materialized_contexts": sum(coverage.values()),
        "positive_context_slots": sum(coverage[s, "positive_context_slot"] for s in splits),
        "negative_control_slots": sum(coverage[s, "negative_abstention_control_slot"] for s in splits),
        "materialized_board_family_units": len(positive_families),
    }
    for key, actual in expected.items():
        if type(counts.get(key)) is not int or counts[key] != actual:
            raise ValueError(f"declared coverage differs: {key}")


def canonical_cards(hand, suit_map):
    return tuple(sorted(card[0] + suit_map[card[1]] for card in hand))


def validate_physical_split_isolation(contexts):
    """Reject board and weighted opponent-range reuse under any suit permutation."""
    boards, ranges = {}, {}
    for context in contexts:
        split = context["split"]
        board = cards(context["board"], 5)
        seat = context["hero_seat"]
        if type(seat) is not int or seat not in (0, 1):
            raise ValueError("invalid seat")
        opponent = parse_range(context[f"range{1-seat}_rows"], board)
        total = sum(opponent.values())
        board_key = min(canonical_cards(board, suits) for suits in SUIT_PERMUTATIONS)
        range_key = min(tuple(sorted((canonical_cards(hand, suits), weight / total)
                                     for hand, weight in opponent.items() if weight))
                        for suits in SUIT_PERMUTATIONS)
        for seen, key, label in ((boards, board_key, "suit-isomorphic board"),
                                 (ranges, range_key, "weighted opponent range")):
            if key in seen and seen[key] != split:
                raise ValueError(f"{label} overlaps splits")
            seen[key] = split


def build_report(path, expected_sha256):
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != expected_sha256:
        raise ValueError("physical fixture digest differs")
    fixture = decode_json_object(raw)
    if (fixture.get("schema") != "pe-555-prospective-economic-factorial-fixture/v2.1"
            or fixture.get("candidate_outcomes_read") is not False
            or fixture.get("materialization_generation") != "physical-v2.1-generation-6"):
        raise ValueError("unexpected physical fixture generation")
    validate_coverage(fixture["contexts"], fixture["counts"])
    validate_physical_split_isolation(fixture["contexts"])
    pairs, controls, ids = defaultdict(dict), [], set()
    for context in fixture["contexts"]:
        cid = context["context_id"]
        if cid in ids:
            raise ValueError("duplicate context")
        ids.add(cid)
        if context["design_slot"] == "negative_abstention_control_slot":
            inspect_context(context)
            if not context.get("designed_arm_scope") or any(context["designed_arm_scope"].values()):
                raise ValueError("negative control has declared eligible selector scope")
            controls.append(cid)
            continue
        if context["design_slot"] != "positive_context_slot":
            raise ValueError("unexpected design slot")
        variant, pair_id = context["blocker_variant"], context["matched_pair_id"]
        if variant not in ("high_blocker", "low_blocker") or variant in pairs[pair_id]:
            raise ValueError("invalid or repeated pair variant")
        pairs[pair_id][variant] = context
    results = {}
    for pair_id, variants in sorted(pairs.items()):
        if set(variants) != {"high_blocker", "low_blocker"}:
            raise ValueError("incomplete matched pair")
        results[pair_id] = compare_pair(variants["high_blocker"], variants["low_blocker"])
    summary = {}
    for pair_id, result in results.items():
        split = pairs[pair_id]["high_blocker"]["split"]
        row = summary.setdefault(split, {"pairs": 0, "positive_combo_tv": 0, "positive_class_tv": 0})
        row["pairs"] += 1
        row["positive_combo_tv"] += int(Fraction(result["conditional_combo_total_variation"]) > 0)
        row["positive_class_tv"] += int(Fraction(result["conditional_showdown_class_total_variation"]) > 0)
    oracle_path = Path(__file__).with_name("independent_plo4_oracle.py")
    return {"schema": "pe-factorial-structural-identifiability/v1", "fixture_sha256": digest,
            "rank_oracle_sha256": hashlib.sha256(oracle_path.read_bytes()).hexdigest(),
            "summary": summary, "pairs": results, "negative_control_ids": sorted(controls),
            "scope": "Structural support only. No native solver, policy outcomes or EVs were evaluated.",
            "interpretation": "Combo TV bounds any difference in a shared opponent response probability. "
                              "A positive bound does not establish a realized response difference or causal effect."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build_report(args.fixture, args.sha256)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
