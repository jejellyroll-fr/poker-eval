"""Differential PLO4 showdown check against the repository's C evaluator.

Build the probe as described in README.md, then run with its library path.
The independent oracle never imports this adapter.
"""
import argparse
import ctypes
import json
from functools import lru_cache

from .plo4 import DECK, FLOP, RANKS, SUITS, compatible_pairs, omaha, runouts


def mask(cards):
    return sum(1 << (RANKS.index(c[0]) + 13 * SUITS.index(c[1])) for c in cards)


def compare(library):
    probe = ctypes.CDLL(library).node_lock_omaha_strength
    probe.argtypes = [ctypes.c_uint64, ctypes.c_uint64]
    probe.restype = ctypes.c_int64

    @lru_cache(maxsize=50000)
    def strength(hole, board):
        value = probe(mask(hole), mask(board))
        if value < 0:
            raise RuntimeError("production evaluator rejected valid cards")
        return value

    checked = 0
    mismatches = []
    for a, b, _ in compatible_pairs():
        for turn, river in runouts(a, b):
            board = tuple(sorted((*FLOP, turn, river)))
            ref_a, ref_b = omaha(a, board), omaha(b, board)
            prod_a = strength(a, board)
            prod_b = strength(b, board)
            ref_sign = (ref_a > ref_b) - (ref_a < ref_b)
            prod_sign = (prod_a > prod_b) - (prod_a < prod_b)
            checked += 1
            if ref_sign != prod_sign:
                mismatches.append({"a": a, "b": b, "board": board,
                                   "oracle": ref_sign, "production": prod_sign})
    return {"ordered_deals_compared": checked, "mismatches": mismatches,
            "comparison": "relative rank including ties, not evaluator encoding"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("library")
    args = parser.parse_args()
    result = compare(args.library)
    print(json.dumps(result, indent=2))
    raise SystemExit(bool(result["mismatches"]))
