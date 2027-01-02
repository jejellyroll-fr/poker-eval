"""Bounded shared-board showdown reference for NLHE and PLO4."""

import argparse
import itertools
import json
from pathlib import Path

from settlement import ModelError, allocate_boards, integer, joint_boards, settle_hilo_pots, settle_pots

RANK = {rank: value for value, rank in enumerate("23456789TJQKA", 2)}


def five_score(cards):
    """Return a lexicographically comparable five-card high-hand score."""
    ranks = sorted((RANK[c[0]] for c in cards), reverse=True)
    groups = sorted(((ranks.count(r), r) for r in set(ranks)), reverse=True)
    flush = len({c[1] for c in cards}) == 1
    unique = sorted(set(ranks), reverse=True)
    straight = (unique[0] if len(unique) == 5 and unique[0] - unique[-1] == 4
                else 5 if unique == [14, 5, 4, 3, 2] else 0)
    if flush and straight:
        return (8, straight)
    if groups[0][0] == 4:
        return (7, groups[0][1], groups[1][1])
    if [n for n, _ in groups] == [3, 2]:
        return (6, groups[0][1], groups[1][1])
    if flush:
        return (5, *ranks)
    if straight:
        return (4, straight)
    if groups[0][0] == 3:
        return (3, groups[0][1], *sorted((r for n, r in groups[1:]), reverse=True))
    if groups[0][0] == groups[1][0] == 2:
        return (2, max(groups[0][1], groups[1][1]), min(groups[0][1], groups[1][1]), groups[2][1])
    if groups[0][0] == 2:
        return (1, groups[0][1], *sorted((r for n, r in groups[1:]), reverse=True))
    return (0, *ranks)


def hand_score(private, board, variant):
    if variant == "nlhe":
        return max(five_score(hand) for hand in itertools.combinations(private + board, 5))
    return max(five_score(hole + public)
               for hole in itertools.combinations(private, 2)
               for public in itertools.combinations(board, 3))


def plo8_low_score(private, board):
    """Lowest ace-to-five eight-or-better score, or None if unqualified."""
    scores = []
    for hole in itertools.combinations(private, 2):
        for public in itertools.combinations(board, 3):
            ranks = [1 if c[0] == "A" else RANK[c[0]] for c in hole + public]
            if len(set(ranks)) == 5 and max(ranks) <= 8:
                scores.append(tuple(sorted(ranks, reverse=True)))
    return min(scores) if scores else None


def showdown(deck, private, dead, boards, contributions, folded, button, variant,
             board_weights=None, pot_board_weights=None):
    """Settle a fully revealed hand. Contributions include any uncalled chips."""
    if variant not in ("nlhe", "plo4", "plo4_hilo8"):
        raise ModelError("only nlhe, plo4 and plo4_hilo8 are supported")
    if not isinstance(private, list) or not 2 <= len(private) <= 8:
        raise ModelError("two to eight dealt seats required")
    n = len(private)
    if not isinstance(boards, list) or len(boards) != 2 or any(
            not isinstance(b, list) or len(b) != 5 for b in boards):
        raise ModelError("two complete boards required")
    if board_weights is not None:
        if not isinstance(board_weights, (list, tuple)) or len(board_weights) != len(boards):
            raise ModelError("one weight per board required")
        allocate_boards(0, board_weights)
    if pot_board_weights is not None:
        if board_weights is not None or not isinstance(pot_board_weights, (list, tuple)) or not pot_board_weights:
            raise ModelError("supply either common or per-pot board weights")
        if len(pot_board_weights) > n - 1:
            raise ModelError("too many pot board weights")
        for row in pot_board_weights:
            if not isinstance(row, (list, tuple)) or len(row) != len(boards):
                raise ModelError("one weight per board required")
            allocate_boards(0, row)
    if any(not isinstance(p, list) or len(p) != (2 if variant == "nlhe" else 4) for p in private):
        raise ModelError("incorrect private-card count")
    # Validate all cards, including folded seats, against the common deck.
    list(joint_boards(deck, private, dead, boards, [0, 0], max_deals=1))
    integer(button, "button", 0, n - 1)
    if not isinstance(contributions, list) or len(contributions) != n:
        raise ModelError("one contribution per seat required")
    contributions = [integer(v, "contribution", 0, 10**15) for v in contributions]
    if not isinstance(folded, list):
        raise ModelError("folded must be a seat list")
    folded = [integer(p, "folded seat", 0, n - 1) for p in folded]
    if len(set(folded)) != len(folded) or len(folded) == n:
        raise ModelError("invalid folded seats")
    scores = [[hand_score(p, b, variant) if seat not in folded else None
               for seat, p in enumerate(private)] for b in boards]
    lows = ([[plo8_low_score(p, b) if seat not in folded else None
              for seat, p in enumerate(private)] for b in boards]
            if variant == "plo4_hilo8" else None)
    pots, refunds = [], [0] * n
    previous = 0
    for level in sorted(set(contributions) - {0}):
        contributors = [p for p in range(n) if contributions[p] >= level]
        amount = (level - previous) * len(contributors)
        previous = level
        if len(contributors) == 1:
            if contributors[0] in folded:
                raise ModelError("a folded seat cannot receive an uncalled bet")
            refunds[contributors[0]] += amount
            continue
        eligible = [p for p in contributors if p not in folded]
        if not eligible:
            raise ModelError("pot has no eligible seat")
        winners = []
        for score in scores:
            best = max(score[p] for p in eligible)
            winners.append([p for p in eligible if score[p] == best])
        pot = {"amount": amount, "eligible": eligible, "winners": winners}
        if board_weights is not None:
            pot["board_weights"] = list(board_weights)
        if lows is not None:
            low_winners = []
            for score in lows:
                qualified = [p for p in eligible if score[p] is not None]
                best = min((score[p] for p in qualified), default=None)
                low_winners.append([p for p in qualified if score[p] == best])
            pot["low_winners"] = low_winners
        # Folded contribution thresholds do not create a new contested pot.
        if pots and pots[-1]["eligible"] == eligible:
            pots[-1]["amount"] += amount
        else:
            pots.append(pot)
    if pot_board_weights is not None:
        if len(pots) > len(pot_board_weights):
            raise ModelError("insufficient pot board weights")
        for pot, row in zip(pots, pot_board_weights):
            pot["board_weights"] = list(row)
    settle = settle_hilo_pots if lows is not None else settle_pots
    awards = settle(n, button, 2, pots) if pots else [0] * n
    awards = [a + r for a, r in zip(awards, refunds)]
    if sum(awards) != sum(contributions):
        raise ModelError("pot conservation failed")
    return {"awards": awards, "refunds": refunds, "pots": pots}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.fixture.read_text(encoding="utf-8"))
        if data.pop("schema", None) != "pe-multiboard-showdown/v1":
            raise ModelError("unsupported schema")
        result = showdown(**data)
        print(json.dumps({"schema": "pe-multiboard-showdown-result/v1", **result}, sort_keys=True))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.exit(2, f"multiboard showdown: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
