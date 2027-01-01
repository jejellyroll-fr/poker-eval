"""Derive next-card chance and reach from an explicit weighted joint range."""
from dataclasses import dataclass, replace
from fractions import Fraction

from .report import _cards, next_card_report, ordered_runouts


@dataclass(frozen=True)
class JointDeal:
    pockets: tuple  # two disjoint private-card tuples
    weight: object  # unnormalized joint weight at the parent board
    reach_by_card: dict  # conditional decision reach for each card legal in this deal


def _fraction(value):
    try:
        return Fraction(str(value)) if isinstance(value, float) else Fraction(value)
    except (ValueError, TypeError, ZeroDivisionError, OverflowError) as error:
        raise ValueError("invalid rational weight or reach") from error


def next_card_distribution(board, dead, deals):
    """Return exact marginal chance and conditional reach for every public card.

    The joint weights describe the parent-board distribution before the actions
    included in reach_by_card. Each reach is conditional on the private deal
    and the next card. Uniform dealing is conditional on all known cards.
    """
    board, dead = _cards(board), _cards(dead)
    cards = [p[0] for p in ordered_runouts(board, dead)]
    if not cards:
        raise ValueError("no legal public next cards")
    chance = {c: Fraction(0) for c in cards}
    exposure = dict(chance)
    total, seen = Fraction(0), set()
    unavailable = set(board + dead)
    for deal in deals:
        if len(deal.pockets) != 2:
            raise ValueError("two private pockets required")
        pockets = tuple(_cards(pocket) for pocket in deal.pockets)
        private = set(pockets[0] + pockets[1])
        if (not pockets[0] or len(pockets[0]) != len(pockets[1]) or
                len(private) != sum(map(len, pockets)) or private & unavailable):
            raise ValueError("invalid or blocked private deal")
        key = tuple(tuple(sorted(p)) for p in pockets)
        if key in seen:
            raise ValueError("duplicate private deal")
        seen.add(key)
        legal = set(cards) - private
        if not legal or set(deal.reach_by_card) != legal:
            raise ValueError("reach must cover exactly the legal cards for each deal")
        weight = _fraction(deal.weight)
        if weight < 0:
            raise ValueError("negative joint weight")
        total += weight
        for card in legal:
            reach = _fraction(deal.reach_by_card[card])
            if not 0 <= reach <= 1:
                raise ValueError("invalid conditional reach")
            mass = weight / len(legal)
            chance[card] += mass
            exposure[card] += mass * reach
    if total <= 0:
        raise ValueError("positive joint mass required")
    return ({c: v / total for c, v in chance.items()},
            {c: exposure[c] / chance[c] if chance[c] else Fraction(0) for c in cards})


def next_card_joint_report(board, dead, template, rows, deals):
    """Attach derived reach to policy rows whose reach is explicitly absent."""
    board, dead = _cards(board), _cards(dead)
    chance, reach = next_card_distribution(board, dead, deals)
    enriched = []
    for card, row in rows:
        if card not in reach or row.reach is not None:
            raise ValueError("unknown card or duplicate reach evidence")
        enriched.append((card, replace(row, reach=float(reach[card]))))
    report = next_card_report(board, dead, template, enriched,
                              {c: float(p) for c, p in chance.items()})
    report["chance_model"] = "joint_private_deals_uniform_remaining_deck"
    return report
