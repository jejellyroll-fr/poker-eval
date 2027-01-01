"""Bounded postflop check/jam, fold/call betting transitions."""

import argparse
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path

from bomb_pot import bomb_pot_start
from restricted_actions import legal_actions
from settlement import ModelError, integer


@dataclass(frozen=True)
class BettingState:
    button: int
    limit: str
    fixed_raise: int | None
    street: int
    remaining: tuple[int, ...]
    contributions: tuple[int, ...]
    street_paid: tuple[int, ...]
    folded: tuple[int, ...]
    pending: tuple[int, ...]
    target: int
    status: str
    fold_or_allin: bool = False


def _order(button, seats, n):
    return tuple(sorted(seats, key=lambda p: (p - button - 1) % n))


def start_betting(stacks, button, ante, limit, fixed_raise=None, fold_or_allin=False):
    """Initialize a bomb pot. Street 0 is the flop, 1 the turn, 2 the river."""
    initial = bomb_pot_start(stacks, button, ante)
    if type(fold_or_allin) is not bool:
        raise ModelError("invalid fold-or-all-in restriction")
    if limit not in ("nl", "pl", "fl"):
        raise ModelError("invalid betting limit")
    if limit == "fl":
        fixed_raise = integer(fixed_raise, "fixed_raise", 1, 10**15)
    elif fixed_raise is not None:
        raise ModelError("fixed_raise is only valid for fixed limit")
    n = len(stacks)
    pending = tuple(initial["action_order"])
    return BettingState(button, limit, fixed_raise, 0, tuple(initial["remaining"]),
                        tuple(initial["contributions"]), (0,) * n, (), pending, 0,
                        "betting" if pending else "runout", fold_or_allin)


def actions(state):
    """Return legal actions in the declared one-aggression-per-street game."""
    if state.status != "betting" or not state.pending:
        return ()
    actor = state.pending[0]
    owed = state.target - state.street_paid[actor]
    if owed > 0:
        if state.fold_or_allin and state.remaining[actor] > owed:
            return ("fold",)
        return ("fold", "call")
    options = legal_actions(stack=state.remaining[actor], to_call=0,
                            pot=sum(state.contributions), limit=state.limit,
                            can_raise=state.target == 0, fixed_raise=state.fixed_raise)
    return tuple(options)


def step(state, action):
    """Apply one action and close the street when everyone has responded.

    Board deals are supplied separately by the shared-deck chance port.
    """
    if action not in actions(state):
        raise ModelError("illegal action for current betting state")
    n = len(state.remaining)
    actor = state.pending[0]
    remaining, total, paid = map(list, (state.remaining, state.contributions, state.street_paid))
    folded = set(state.folded)
    pending = list(state.pending[1:])
    target = state.target
    if action == "fold":
        folded.add(actor)
    else:
        amount = (remaining[actor] if action == "all-in" else
                  min(remaining[actor], target - paid[actor]) if action == "call" else 0)
        remaining[actor] -= amount
        total[actor] += amount
        paid[actor] += amount
        if action == "all-in":
            target = paid[actor]
            # Start immediately clockwise after the bettor.
            pending = list(_order(actor, (p for p in range(n) if p != actor and p not in folded
                                          and remaining[p] > 0 and paid[p] < target), n))
    live = [p for p in range(n) if p not in folded]
    if len(live) == 1:
        pending = []
    status = "betting"
    street = state.street
    if not pending:
        # Refund the unmatched portion of the largest street contribution.
        ranked = sorted(range(n), key=lambda p: paid[p], reverse=True)
        excess = paid[ranked[0]] - paid[ranked[1]]
        if excess:
            winner = ranked[0]
            paid[winner] -= excess
            total[winner] -= excess
            remaining[winner] += excess
        target = max(paid)
        if len(live) == 1:
            status = "uncontested"
        elif street == 2:
            status = "showdown"
        elif sum(remaining[p] > 0 for p in live) < 2:
            status = "runout"
        else:
            street += 1
            paid = [0] * n
            target = 0
            pending = list(_order(state.button, (p for p in live if remaining[p] > 0), n))
    return replace(state, street=street, remaining=tuple(remaining), contributions=tuple(total),
                   street_paid=tuple(paid), folded=tuple(sorted(folded)), pending=tuple(pending),
                   target=target, status=status)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.fixture.read_text(encoding="utf-8"))
        if data.pop("schema", None) != "pe-bomb-betting/v1":
            raise ModelError("unsupported schema")
        sequence = data.pop("actions")
        state = start_betting(**data)
        for action in sequence:
            state = step(state, action)
        print(json.dumps({"schema": "pe-bomb-betting-result/v1", "state": asdict(state),
                          "legal_actions": actions(state)}, sort_keys=True))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.exit(2, f"bomb betting: {error}\n")


if __name__ == "__main__":
    main()
