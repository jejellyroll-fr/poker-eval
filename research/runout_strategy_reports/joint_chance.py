"""Derive ordered public chance and reach from an explicit weighted joint range."""
from dataclasses import dataclass, replace
from fractions import Fraction
from math import isclose

from .report import _cards, next_card_report, ordered_runout_report, ordered_runouts


@dataclass(frozen=True)
class JointDeal:
    pockets: tuple  # two disjoint private-card tuples
    weight: object  # unnormalized joint weight at the parent board
    reach_by_card: dict  # conditional decision reach for each card legal in this deal


@dataclass(frozen=True)
class OrderedJointDeal:
    pockets: tuple
    weight: object
    reach_by_runout: dict  # conditional reach keyed by ordered (turn, river)


def _fraction(value):
    try:
        return Fraction(str(value)) if isinstance(value, float) else Fraction(value)
    except (ValueError, TypeError, ZeroDivisionError, OverflowError) as error:
        raise ValueError("invalid rational weight or reach") from error


def _private_deal(deal, unavailable, seen, width):
    if len(deal.pockets) != 2:
        raise ValueError("two private pockets required")
    pockets = tuple(_cards(pocket) for pocket in deal.pockets)
    count = len(pockets[0])
    private = set(pockets[0] + pockets[1])
    if (count not in (2, 4, 5, 6) or len(pockets[1]) != count or
            (width is not None and count != width) or
            len(private) != 2 * count or private & unavailable):
        raise ValueError("invalid, blocked or inconsistent private-card width")
    key = tuple(tuple(sorted(p)) for p in pockets)
    if key in seen:
        raise ValueError("duplicate private deal")
    seen.add(key)
    return private, count


def _check_width(width):
    if width is not None and (type(width) is not int or width not in (2, 4, 5, 6)):
        raise ValueError("invalid declared private-card width")


def next_card_distribution(board, dead, deals, *, hand_card_count=None):
    """Return exact marginal chance and conditional reach for every public card.

    The joint weights describe the parent-board distribution before the actions
    included in reach_by_card. Each reach is conditional on the private deal
    and the next card. Uniform dealing is conditional on all known cards.
    """
    _check_width(hand_card_count)
    board, dead = _cards(board), _cards(dead)
    cards = [p[0] for p in ordered_runouts(board, dead)]
    if not cards:
        raise ValueError("no legal public next cards")
    chance = {c: Fraction(0) for c in cards}
    exposure = dict(chance)
    total, seen = Fraction(0), set()
    unavailable = set(board + dead)
    for deal in deals:
        private, hand_card_count = _private_deal(deal, unavailable, seen, hand_card_count)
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


def _with_joint_reach(rows, reach, native_keys):
    enriched = []
    for key, row in rows:
        if key not in reach:
            raise ValueError("unknown joint outcome")
        if native_keys is not None and key in native_keys:
            if row.reach is None or not isclose(row.reach, float(reach[key]), rel_tol=1e-9, abs_tol=0.):
                raise ValueError("native and joint conditional reach differ")
        elif row.reach is not None:
            raise ValueError("duplicate reach evidence")
        enriched.append((key, replace(row, reach=float(reach[key]))))
    return enriched


def next_card_joint_report(board, dead, template, rows, deals, *, hand_card_count=None, native_keys=None):
    """Attach derived reach to policy rows whose reach is explicitly absent."""
    board, dead = _cards(board), _cards(dead)
    deals = tuple(deals)
    chance, reach = next_card_distribution(board, dead, deals, hand_card_count=hand_card_count)
    enriched = _with_joint_reach(rows, reach, native_keys)
    report = next_card_report(board, dead, template, enriched,
                              {c: float(p) for c, p in chance.items()})
    report["chance_model"] = "joint_private_deals_uniform_remaining_deck"
    report["hand_card_count"] = len(deals[0].pockets[0])
    return report


def ordered_runout_distribution(board, dead, deals, *, hand_card_count=None):
    """Return turn chance, conditional river chance and board-conditional reach.

    Deal weights apply before actions included in reach_by_runout. The two
    public cards are drawn without replacement from each deal's remaining deck.
    Zero-probability turns use a uniform conditional distribution by convention.
    """
    _check_width(hand_card_count)
    board, dead = _cards(board), _cards(dead)
    if len(board) != 3:
        raise ValueError("a flop is required")
    pairs = list(ordered_runouts(board, dead, 2))
    if not pairs:
        raise ValueError("two legal public cards are required")
    turns = sorted({t for t, _ in pairs})
    chance = {pair: Fraction(0) for pair in pairs}
    exposure = dict(chance)
    unavailable, seen, total = set(board + dead), set(), Fraction(0)
    for deal in deals:
        private, hand_card_count = _private_deal(deal, unavailable, seen, hand_card_count)
        legal = [pair for pair in pairs if not private.intersection(pair)]
        if not legal or set(deal.reach_by_runout) != set(legal):
            raise ValueError("reach must cover exactly the legal ordered runouts for each deal")
        weight = _fraction(deal.weight)
        if weight < 0:
            raise ValueError("negative joint weight")
        total += weight
        mass = weight / len(legal)
        for pair in legal:
            reach = _fraction(deal.reach_by_runout[pair])
            if not 0 <= reach <= 1:
                raise ValueError("invalid conditional reach")
            chance[pair] += mass
            exposure[pair] += mass * reach
    if total <= 0:
        raise ValueError("positive joint mass required")
    turn_weights = {t: sum(chance[t, r] for r in turns if r != t) / total for t in turns}
    river_weights, reach_by_pair = {}, {}
    for t in turns:
        rivers = [r for r in turns if r != t]
        turn_mass = turn_weights[t] * total
        river_weights[t] = {r: chance[t, r] / turn_mass if turn_mass else Fraction(1, len(rivers))
                            for r in rivers}
        for r in rivers:
            reach_by_pair[t, r] = exposure[t, r] / chance[t, r] if chance[t, r] else Fraction(0)
    return turn_weights, river_weights, reach_by_pair


def ordered_runout_joint_report(board, dead, template, rows, deals, *, hand_card_count=None, native_keys=None):
    """Report ordered river decisions with joint-derived chance and reach."""
    board, dead = _cards(board), _cards(dead)
    deals = tuple(deals)
    turns, rivers, reach = ordered_runout_distribution(board, dead, deals, hand_card_count=hand_card_count)
    enriched = _with_joint_reach(rows, reach, native_keys)
    report = ordered_runout_report(board, dead, template, enriched,
                                   {t: float(w) for t, w in turns.items()},
                                   {t: {r: float(w) for r, w in weights.items()}
                                    for t, weights in rivers.items()})
    report["chance_model"] = "joint_private_deals_uniform_remaining_deck"
    report["hand_card_count"] = len(deals[0].pockets[0])
    return report
