"""Bounded PLO4/5/6 turn/river abstraction comparisons in the original game."""
import argparse
from itertools import combinations, product
import hashlib
import json
import random
import time

try:
    import resource
except ImportError:  # Windows has no resource module.
    resource = None

from research.abstraction_eval import plo_turn_quality as game
from research.node_lock_wave1.plo4 import DECK, rank5


# Include a weak draw to expose differences hidden by the one-sided PLO4 control.
BASE_HANDS = ((game.HANDS[0][0], ("2c", "3h", "5s", "7c")), game.HANDS[1])


def fixture(size):
    if size not in (4, 5, 6):
        raise ValueError("expected PLO4, PLO5 or PLO6")
    reserved = set((*game.FLOP, *game.TURNS, *game.RIVERS))
    reserved.update(c for seat in BASE_HANDS for hand in seat for c in hand)
    available = [c for c in DECK if c not in reserved]
    # Deterministic research fixture, unrelated to security.
    random.Random(346).shuffle(available)  # nosec B311
    return tuple(tuple(tuple(hand) + tuple(available.pop() for _ in range(size - 4))
                       for hand in seat) for seat in BASE_HANDS)


def make_deals(hands):
    def rank(hand, board):
        return max(rank5(tuple(sorted((*h, *b)))) for h in combinations(hand, 2)
                   for b in combinations(board, 3))

    rows = []
    for i, j in product(range(len(hands[0])), range(len(hands[1]))):
        private = (*hands[0][i], *hands[1][j])
        if len(set(private)) != len(private):
            continue
        turns = [t for t in game.TURNS if t not in private]
        for turn in turns:
            rivers = [r for r in game.RIVERS if r not in private and r != turn]
            for river in rivers:
                board = (*game.FLOP, turn, river)
                a, b = rank(hands[0][i], board), rank(hands[1][j], board)
                share = 1. if a > b else 0. if a < b else .5
                weight = game.WEIGHTS[0][i] * game.WEIGHTS[1][j] / len(turns) / len(rivers)
                rows.append((i, j, turn, river, share, weight))
    mass = sum(row[-1] for row in rows)
    if not mass:
        raise ValueError("no compatible deals")
    return [(*row[:-1], row[-1] / mass) for row in rows]


def run(size, checkpoints):
    started = time.perf_counter()
    hands = fixture(size)
    rows = make_deals(hands)
    preprocessing = time.perf_counter() - started
    spec = {"hole_cards": size, "hands": hands, "flop": game.FLOP,
            "turns": game.TURNS, "rivers": game.RIVERS, "weights": game.WEIGHTS,
            "pot_bb": 10, "contribution_bb": 5, "bet": "pot", "raises": False, "rake": 0}
    runs = {mode: game.train(rows, mode, checkpoints) for mode in game.MODES}
    hits = {mode: {str(t): next((r["iteration"] for r in records
                                if r["original_nashconv_bb"] <= t), None)
                   for t in game.TARGETS} for mode, records in runs.items()}
    peak_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss if resource else None
    return {"specification": spec,
            "fixture_sha256": hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest(),
            "legal_deals": len(rows), "preprocessing_seconds": preprocessing,
            "process_peak_rss": peak_rss,
            "runs": runs, "first_observed_original_targets": hits}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoints", type=int, nargs="+", default=(10, 100, 500))
    args = parser.parse_args()
    print(json.dumps({"schema": "plo-multicard-turn-quality/v1",
                      "scope": "finite weighted hands and public cards, one pot bet per street",
                      "timing": "elapsed includes earlier evaluations; peak RSS uses platform units",
                      "runs": [run(size, args.checkpoints) for size in (4, 5, 6)]},
                     indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
