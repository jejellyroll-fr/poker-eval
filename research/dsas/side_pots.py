"""Exact high-only three-seat side-pot experiment. Folded hands still block."""
from fractions import Fraction as F

from .operator import Hand, sparse, validate


def layers(invested, folded):
    """Return contestable (amount, eligible seats) layers and uncalled refunds."""
    if len(invested) != 3 or len(folded) != 3 or any(type(x) is not bool for x in folded):
        raise ValueError("three investments and fold flags required")
    if all(folded) or any(type(x) not in (int, F) or x < 0 for x in invested):
        raise ValueError("nonnegative rational investments and a live seat required")
    pots, refunds, previous = [], [F(0)] * 3, F(0)
    for level in sorted(set(map(F, invested)) - {F(0)}):
        contributors = tuple(i for i, x in enumerate(invested) if x >= level)
        amount = (level - previous) * len(contributors)
        if len(contributors) == 1:
            if folded[contributors[0]]:
                raise ValueError("uncalled contribution belongs to a folded seat")
            refunds[contributors[0]] += amount
        else:
            eligible = tuple(i for i in contributors if not folded[i])
            if not eligible:
                raise ValueError("pot layer has no eligible seat")
            pots.append((amount, eligible))
        previous = level
    return tuple(pots), tuple(refunds)


def sparse_side_pots(ranges, invested, folded, hero=0, board=0):
    """Return per-hero (legal opponent mass, gross mass, net utility mass)."""
    validate(ranges, board)
    if type(hero) is not int or not 0 <= hero < 3:
        raise ValueError("invalid hero")
    if any(type(h.weight) not in (int, F) for rows in ranges for h in rows):
        raise ValueError("side-pot experiment requires rational weights")
    pots, refunds = layers(invested, folded)
    opponents = tuple(i for i in range(3) if i != hero)
    results = []
    for h in ranges[hero]:
        def relative(seat, eligible):
            return [Hand(o.mask, o.weight,
                         (0 if seat not in eligible or o.rank < h.rank else
                          1 if o.rank == h.rank else 2)) for o in ranges[seat]]
        neutral = [Hand(h.mask, h.weight, 1)]
        # Even folded and ineligible players retain their private-card blockers.
        mass = sparse((neutral, *(relative(i, ()) for i in opponents)), board)[0][0][0]
        gross = mass * refunds[hero]
        for amount, eligible in pots:
            if hero in eligible:
                share = sparse((neutral, *(relative(i, eligible) for i in opponents)), board)[0][0][1]
                gross += amount * share
        results.append((mass, gross, gross - F(invested[hero]) * mass))
    return results


def direct_side_pots(ranges, invested, folded, hero=0, board=0):
    """Independent legal-triple settlement, including uncalled chips."""
    validate(ranges, board)
    if type(hero) is not int or not 0 <= hero < 3:
        raise ValueError("invalid hero")
    pots, refunds = layers(invested, folded)
    opponents = tuple(i for i in range(3) if i != hero)
    results = []
    for h in ranges[hero]:
        mass = gross = F(0)
        for b in ranges[opponents[0]]:
            for c in ranges[opponents[1]]:
                if h.mask & b.mask or h.mask & c.mask or b.mask & c.mask:
                    continue
                hands = {hero: h, opponents[0]: b, opponents[1]: c}
                weight = F(b.weight) * F(c.weight)
                mass += weight
                payout = refunds[hero]
                for amount, eligible in pots:
                    best = max(hands[i].rank for i in eligible)
                    winners = tuple(i for i in eligible if hands[i].rank == best)
                    if hero in winners:
                        payout += amount / len(winners)
                gross += weight * payout
        results.append((mass, gross, gross - F(invested[hero]) * mass))
    return results
