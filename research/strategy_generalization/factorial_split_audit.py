#!/usr/bin/env python3
"""Check frozen factorial splits for card- and weighted-range isomorphism."""
import argparse
import hashlib
import itertools
import json
from collections import defaultdict
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

from factorial_identifiability import cards, parse_range
from minimax_json import decode_json_object

FIXTURE_SHA256 = "840720cba3f617bfacd508570b6451ebedabf6c1193ef7c234d0f1879347cdd2"
HISTORICAL = {
    "v2": ("prospective-economic-heldout-v2.json",
           "aca81cfeedf993c84d5579a0e22b055d74c63264cc82d2a3c7cb45d14313097f"),
    "v3": ("prospective-economic-factorial-v3.json",
           "1d5117dc91e17b47feddae29a32c47c98cd739ce1fa552db1f973d30af589c44"),
}
SPLITS = ("development", "validation", "final_test")
SUITS = "cdhs"
MAPPINGS = tuple(dict(zip(SUITS, permutation)) for permutation in itertools.permutations(SUITS))


def digest(value):
    return hashlib.sha256(json.dumps(value, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


def mapped(hand, mapping):
    return "".join(sorted(card[0] + mapping[card[1]] for card in hand))


def board_key(board):
    return min(mapped(board, mapping) for mapping in MAPPINGS)


@lru_cache(maxsize=1024)
def range_key(rows):
    total = sum(weight for _, weight in rows)
    if total <= 0:
        raise ValueError("range has no mass")
    return min(tuple(sorted((mapped(hand, mapping), weight / total) for hand, weight in rows if weight))
               for mapping in MAPPINGS)


def audit_context(context):
    board = cards(context["board"], 5)
    key = board_key(board)
    if key != context["board_family_key"]:
        raise ValueError("declared board family key differs")
    seat = context["hero_seat"]
    if type(seat) is not int or seat not in (0, 1):
        raise ValueError("invalid hero seat")
    opponent = parse_range(context[f"range{1-seat}_rows"], board)
    rows = tuple(sorted(opponent.items()))
    normalized = range_key(rows)
    serial = [(hand, str(weight)) for hand, weight in normalized]
    return {"board": digest(key), "opponent_weighted_range": digest(serial),
            "range_seed": str(context["range_seed"])}


def find_conflicts(records):
    groups = defaultdict(lambda: defaultdict(list))
    for cid, (split, keys) in records.items():
        for kind, key in keys.items():
            groups[(kind, key)][split].append(cid)
    return [{"kind": kind, "identity": key, "contexts_by_split": {
                split: sorted(ids) for split, ids in sorted(splits.items())}}
            for (kind, key), splits in sorted(groups.items()) if len(splits) > 1]


def historical_conflicts(records, directory):
    """Compare exact identities against pinned historical physical fixtures."""
    current = defaultdict(list)
    for cid, (split, keys) in records.items():
        for kind in ("board", "opponent_weighted_range"):
            current[(kind, keys[kind])].append((split, cid))
    conflicts = []
    for generation, (name, expected) in HISTORICAL.items():
        raw = (directory / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError(f"historical fixture digest differs: {generation}")
        fixture = decode_json_object(raw)
        if fixture.get("outcomes_inspected_before_freeze") is not False:
            raise ValueError(f"unexpected historical fixture state: {generation}")
        for context in fixture["contexts"]:
            board = cards(context["board"], 5)
            seat = context["hero_seat"]
            if type(seat) is not int or seat not in (0, 1):
                raise ValueError("invalid historical hero seat")
            text = context[f"range{1-seat}"]
            rows = []
            for entry in text.split(","):
                hand, weight = entry.split(":")
                rows.append({"hand": hand, "weight": weight})
            opponent = parse_range(rows, board)
            normalized = range_key(tuple(sorted(opponent.items())))
            keys = {"board": digest(board_key(board)),
                    "opponent_weighted_range": digest([(hand, str(w)) for hand, w in normalized])}
            for kind, key in keys.items():
                for split, cid in sorted(current.get((kind, key), [])):
                    conflicts.append({"kind": kind, "historical_generation": generation,
                                      "historical_context": context["context_id"],
                                      "current_context": cid, "current_split": split})
    return conflicts


def build_report(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != FIXTURE_SHA256:
        raise ValueError("fixture digest differs from frozen generation 6")
    fixture = decode_json_object(raw)
    if (fixture.get("schema") != "pe-555-prospective-economic-factorial-fixture/v2.1"
            or fixture.get("candidate_outcomes_read") is not False):
        raise ValueError("unexpected fixture schema or outcome state")
    records = {}
    for context in fixture["contexts"]:
        cid, split = context["context_id"], context["split"]
        if cid in records or split not in SPLITS:
            raise ValueError("duplicate context or unknown split")
        records[cid] = (split, audit_context(context))
    if {split for split, _ in records.values()} != set(SPLITS):
        raise ValueError("missing split")
    conflicts = find_conflicts(records)
    historical = historical_conflicts(records, path.parent)
    return {"schema": "pe-factorial-split-leakage-audit/v1", "fixture_sha256": FIXTURE_SHA256,
            "status": "CONFLICTS_FOUND" if conflicts or historical else "NO_EXACT_CROSS_SPLIT_CONFLICTS",
            "historical_fixture_sha256": {k: v[1] for k, v in HISTORICAL.items()},
            "context_counts": {split: sum(s == split for s, _ in records.values()) for split in SPLITS},
            "contexts": {cid: {"split": split, **keys} for cid, (split, keys) in sorted(records.items())},
            "conflicts": conflicts, "historical_conflicts": historical,
            "scope": "Exact suit-isomorphic boards, independently suit-isomorphic normalized opponent ranges, and declared range seeds.",
            "not_evaluated": ["checkpoint ancestry", "policy export duplication", "near-duplicate range families",
                              "native response or candidate outcomes", "other historical fixtures"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build_report(args.fixture)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return 1 if report["conflicts"] or report["historical_conflicts"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
