"""Export and verify the deterministic PLO4 lane A sampled river ranges.

The canonical range hash matches pe_plo4_weighted_range_hash.  Legal mass
counts ordered compatible seat pairs, with unit weight for each combo.
"""
import argparse
from collections import Counter
import gzip
import hashlib
from itertools import combinations
import json
from pathlib import Path

RANKS = "23456789TJQKA"
SUITS = "cdhs"
U64 = (1 << 64) - 1


def board_cards(board):
    if len(board) != 10:
        raise ValueError("expected five cards")
    cards = [RANKS.index(board[i]) + 13 * SUITS.index(board[i + 1])
             for i in range(0, 10, 2)]
    if len(set(cards)) != 5:
        raise ValueError("duplicate board card")
    return set(cards)


def sample_range(board, count, seed):
    live = [c for c in range(52) if c not in board_cards(board)]
    if not 0 < count <= 178365 or seed < 0:
        raise ValueError("invalid count or seed")
    if count == 178365:
        return sorted(sum(1 << c for c in hand) for hand in combinations(live, 4))
    state = (0x5eed2026 ^ (seed * 0x9e3779b97f4a7c15)) & U64
    hands = set()
    while len(hands) < count:
        hand = 0
        while hand.bit_count() < 4:
            state = (state * 6364136223846793005 + 1442695040888963407) & U64
            hand |= 1 << (live[(state >> 33) % len(live)])
        hands.add(hand)
    return sorted(hands)


def card_ids(mask):
    return [c for c in range(52) if mask & (1 << c)]


def range_hash(hands):
    digest = hashlib.sha256()
    digest.update(f"pe-plo4-weighted-range/v1|{len(hands)}|".encode())
    for hand in hands:
        cards = ",".join(map(str, card_ids(hand)))
        digest.update(f"[{cards}]:3ff0000000000000;".encode())
    return "sha256:" + digest.hexdigest()


def compatible_mass(hands):
    # Inclusion-exclusion over shared cards, including the empty subset.
    counts = Counter({0: len(hands)})
    for hand in hands:
        subset = hand
        while subset:
            counts[subset] += 1
            subset = (subset - 1) & hand
    return sum((-1 if subset.bit_count() % 2 else 1) * count * count
               for subset, count in counts.items())


def evidence(board, count, seed):
    hands = sample_range(board, count, seed)
    return {
        "board": board, "seed": seed, "weight_per_combo": 1,
        "range_hash": range_hash(hands),
        "ordered_compatible_weight": compatible_mass(hands),
        "seat_ranges": "both seats use the same combo list",
        "combos": [f"0x{hand:013x}" for hand in hands],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--board", required=True)
    parser.add_argument("--count", type=int, default=19000)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--expected-hash")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = evidence(args.board, args.count, args.seed)
    if args.expected_hash and result["range_hash"] != args.expected_hash:
        parser.error("native range hash mismatch")
    with args.output.open("wb") as raw:
        with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as compressed:
            compressed.write(json.dumps(result, separators=(",", ":")).encode())
            compressed.write(b"\n")


if __name__ == "__main__":
    main()
