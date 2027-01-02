"""Replay a fixed shared-deck bomb pot through betting and settlement."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path

from betting import actions as legal_actions, start_betting, step
from settlement import ModelError, joint_boards
from showdown import showdown


def replay(*, deck, private, dead, boards, stacks, button, ante, limit,
           variant, actions, fixed_raise=None, board_weights=None, fold_or_allin=False):
    """Replay supplied actions on a fixed deal, revealing cards street by street.

    The complete deal is validated before play. Only public cards available at
    each step appear in the trace. This is a deterministic replay, not a
    strategy solver or a chance sampler.
    """
    if variant not in ("nlhe", "plo4", "plo4_hilo8"):
        raise ModelError("unsupported showdown variant")
    if board_weights is not None:
        from settlement import allocate_boards
        if not isinstance(board_weights, (list, tuple)) or len(board_weights) != 2:
            raise ModelError("one weight per board required")
        allocate_boards(0, board_weights)
    if (not isinstance(private, list) or not isinstance(stacks, list)
            or len(private) != len(stacks)
            or any(not isinstance(p, list) or len(p) != (2 if variant == "nlhe" else 4)
                   for p in private)):
        raise ModelError("one correctly sized private hand per stack required")
    if (not isinstance(boards, list) or len(boards) != 2
            or any(not isinstance(b, list) or len(b) != 5 for b in boards)):
        raise ModelError("two complete ordered boards required")
    # Validate all cards, including future cards and folded players, against
    # the same deck. No future cards are added to the public trace here.
    list(joint_boards(deck, private, dead, boards, [0, 0], max_deals=1))
    if not isinstance(actions, list):
        raise ModelError("actions must be a list")
    state = start_betting(stacks, button, ante, limit, fixed_raise, fold_or_allin)
    trace = []

    def public(current):
        return [b[:3 + current.street] for b in boards]

    trace.append({"event": "start", "boards": public(state), "state": asdict(state)})
    for action in actions:
        if state.status != "betting":
            raise ModelError("actions supplied after betting ended")
        actor, street = state.pending[0], state.street
        legal = legal_actions(state)
        state = step(state, action)
        trace.append({"event": "action", "actor": actor, "street": street,
                      "action": action, "legal": list(legal), "boards": public(state),
                      "state": asdict(state)})
    if state.status == "betting":
        raise ModelError("action sequence ended before the hand")

    if state.status == "uncontested":
        winner = next(p for p in range(len(stacks)) if p not in state.folded)
        awards = [sum(state.contributions) if p == winner else 0 for p in range(len(stacks))]
        settlement = {"awards": awards, "refunds": [0] * len(stacks), "pots": []}
        final_boards = public(state)
    else:
        settlement = showdown(deck, private, dead, boards, list(state.contributions),
                              list(state.folded), button, variant, board_weights)
        final_boards = boards
    final_stacks = [left + award for left, award in zip(state.remaining, settlement["awards"])]
    if sum(final_stacks) != sum(stacks):
        raise ModelError("hand chip conservation failed")
    return {"schema": "pe-multiboard-hand-replay-result/v1", "trace": trace,
            "status": state.status, "final_boards": final_boards,
            "settlement": settlement, "final_stacks": final_stacks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.fixture.read_text(encoding="utf-8"))
        if data.pop("schema", None) != "pe-multiboard-hand-replay/v1":
            raise ModelError("unsupported schema")
        print(json.dumps(replay(**data), sort_keys=True))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.exit(2, f"multiboard hand replay: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
