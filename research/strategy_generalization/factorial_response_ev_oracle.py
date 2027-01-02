"""Independent root-payoff calculation for hypothetical call policies."""
from fractions import Fraction as F
from functools import lru_cache

from independent_plo4_oracle import plo4_rank, showdown_payoff


def cards(text):
    return tuple(text[i:i + 2] for i in range(0, len(text), 2))


@lru_cache(maxsize=16384)
def rank(hand, board):
    return plo4_rank(hand, board)


def root_advantage(context, pot, bet, calls):
    """Compute bet minus check from terminal chip payouts and compatible weights."""
    board, hero = cards(context["board"]), tuple(sorted(cards(context["hero_hand"])))
    hero_rank = rank(hero, board)
    seat = context["hero_seat"]
    total = advantage = F(0)
    for row in context[f"range{1 - seat}_rows"]:
        hand, weight = tuple(sorted(cards(row["hand"]))), F(row["weight"])
        if set(hand) & set(hero) or not weight:
            continue
        other_rank = rank(hand, board)
        # A called bet adds one bet from each player. Both investments are
        # subtracted from the resulting pot by the showdown payoff routine.
        if hero_rank == other_rank:
            checked, called = pot / 2, (pot + 2 * bet) / 2 - bet
        else:
            checked = showdown_payoff(hero_rank, other_rank, pot, 0, 0)[0]
            called = showdown_payoff(hero_rank, other_rank, pot + 2 * bet, bet, bet)[0]
        probability = F(calls.get("".join(hand), "0"))
        if not 0 <= probability <= 1:
            raise ValueError("invalid call probability")
        advantage += weight * ((1 - probability) * pot + probability * called - checked)
        total += weight
    if not total:
        raise ValueError("no compatible opponent mass")
    return advantage / total


def contrast(high, low, pot, bet, calls):
    return root_advantage(high, pot, bet, calls) - root_advantage(low, pot, bet, calls)
