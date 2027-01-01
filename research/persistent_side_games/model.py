"""Bounded offline persistent side-game model. All amounts use exact rationals."""

from dataclasses import dataclass
from fractions import Fraction
from itertools import islice
from typing import Callable

VERSION = "pe-side-game/v1"
MAX_PLAYERS = 8
MAX_HORIZON = 8
MAX_NODES = 100_000


def amount(value):
    if isinstance(value, (bool, float)):
        raise ValueError("use an integer or rational string")
    return Fraction(value)


@dataclass(frozen=True)
class Rules:
    penalty: Fraction
    chip_to_utility: Fraction
    unit: str
    version: str = VERSION

    def __post_init__(self):
        if self.version != VERSION or not self.unit:
            raise ValueError("invalid version or utility unit")
        if not isinstance(self.penalty, Fraction) or self.penalty < 0:
            raise ValueError("penalty must be a nonnegative rational")
        if not isinstance(self.chip_to_utility, Fraction) or self.chip_to_utility <= 0:
            raise ValueError("chip conversion must be a positive rational")


@dataclass(frozen=True)
class State:
    # Stable player IDs are indices. Seat zero is the first position in each hand.
    players: int
    seats: tuple[int, ...]
    marked: frozenset[int] = frozenset()
    hand: int = 0

    def __post_init__(self):
        if not 2 <= self.players <= MAX_PLAYERS or self.hand < 0:
            raise ValueError("invalid player count or hand")
        if len(set(self.seats)) != len(self.seats) or any(
                type(p) is not int or not 0 <= p < self.players for p in self.seats):
            raise ValueError("invalid seats")
        if not self.marked <= frozenset(self.seats):
            raise ValueError("marks must belong to active players")

    def public(self):
        return {"version": VERSION, "players": self.players, "seats": list(self.seats),
                "marked": sorted(self.marked), "hand": self.hand}


def change_membership(state, seats):
    """Apply explicit entry, exit and seating before a hand. New entrants have no mark."""
    seats = tuple(seats)
    return State(state.players, seats, state.marked & frozenset(seats), state.hand)


def settle(state, winners, rules):
    """Mark all tied winners. One remaining unmarked player pays all others equally.

    If a tie marks everyone, reset without a penalty. A hand with fewer than
    two active players has no side-game settlement. Rotate positions after play.
    """
    winners = frozenset(winners)
    active = frozenset(state.seats)
    if not winners or not winners <= active:
        raise ValueError("winners must be active")
    marked = state.marked | winners
    transfers = [Fraction(0) for _ in range(state.players)]
    if len(active) >= 2 and marked != state.marked:
        remaining = active - marked
        if not remaining:
            marked = frozenset()
        elif len(remaining) == 1:
            loser = next(iter(remaining))
            transfers[loser] -= rules.penalty
            for player in active - {loser}:
                transfers[player] += rules.penalty / (len(active) - 1)
            marked = frozenset()
    seats = state.seats[1:] + state.seats[:1]
    return State(state.players, seats, marked, state.hand + 1), tuple(transfers)


@dataclass(frozen=True)
class Outcome:
    winners: tuple[int, ...]  # Positions in the current seats, not player IDs.
    chips: tuple[Fraction, ...]  # Same positions, in chips.
    probability: Fraction


def apply_outcome(state, outcome, rules):
    if len(outcome.chips) != len(state.seats) or any(
            not isinstance(v, Fraction) for v in outcome.chips):
        raise ValueError("one rational chip payoff per seat required")
    if len(set(outcome.winners)) != len(outcome.winners) or any(
            type(i) is not int or not 0 <= i < len(state.seats) for i in outcome.winners):
        raise ValueError("invalid winner positions")
    next_state, transfers = settle(state, (state.seats[i] for i in outcome.winners), rules)
    utility = list(transfers)
    for position, player in enumerate(state.seats):
        utility[player] += outcome.chips[position] * rules.chip_to_utility
    return next_state, tuple(utility), transfers


def distribution(outcomes):
    outcomes = tuple(islice(outcomes, 17))
    if not 1 <= len(outcomes) <= 16 or any(
            not isinstance(o.probability, Fraction) or o.probability <= 0 for o in outcomes):
        raise ValueError("expected 1 to 16 positive rational probabilities")
    if sum(o.probability for o in outcomes) != 1:
        raise ValueError("probabilities must sum to one")
    return outcomes


@dataclass(frozen=True)
class WinnerPlayerPolicy:
    """Public deterministic policy with a verifiable specification."""
    winner_player: int

    def specification(self):
        return {"schema": "pe-side-game-winner-policy/v1", "winner_player": self.winner_player}

    def __call__(self, state, remaining):
        if type(self.winner_player) is not int or self.winner_player not in state.seats:
            raise ValueError("policy winner must be seated")
        return (Outcome((state.seats.index(self.winner_player),),
                        (Fraction(0),) * len(state.seats), Fraction(1)),)


def evaluate(state: State, rules: Rules, horizon: int,
             policy: Callable, max_nodes: int = MAX_NODES):
    """Exact finite-horizon expectation under a fixed public-state policy.

    The policy receives only the public state and remaining horizon. No value
    is assigned to marks remaining at the horizon. The budget counts edges.
    """
    if type(horizon) is not int or not 0 <= horizon <= MAX_HORIZON:
        raise ValueError("horizon out of bounds")
    if type(max_nodes) is not int or not 1 <= max_nodes <= MAX_NODES:
        raise ValueError("node budget out of bounds")
    nodes = 0

    def visit(current, remaining):
        nonlocal nodes
        total = [Fraction(0) for _ in range(current.players)]
        if remaining == 0:
            return total
        for outcome in distribution(policy(current, remaining)):
            nodes += 1
            if nodes > max_nodes:
                raise ValueError("node budget exceeded")
            following, immediate, _ = apply_outcome(current, outcome, rules)
            future = visit(following, remaining - 1)
            for p in range(current.players):
                total[p] += outcome.probability * (immediate[p] + future[p])
        return total

    return tuple(visit(state, horizon)), nodes
