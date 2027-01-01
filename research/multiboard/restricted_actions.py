"""Legal actions for a declared check/fold/all-in postflop restriction."""

import argparse
import json
from pathlib import Path

from settlement import ModelError, integer


def legal_actions(*, stack, to_call, pot, limit, can_raise, fixed_raise=None):
    """Amounts are integer chips. Pot includes all bets already committed.

    An all-in may be a short call or a short raise. The caller supplies
    reopening rights, including any fixed-limit raise cap.
    """
    stack = integer(stack, "stack", 1, 10**15)
    to_call = integer(to_call, "to_call", 0, 10**15)
    pot = integer(pot, "pot", 0, 8 * 10**15)
    if limit not in ("nl", "pl", "fl") or not isinstance(can_raise, bool):
        raise ModelError("invalid betting limit or raise rights")
    if limit == "fl":
        fixed_raise = integer(fixed_raise, "fixed_raise", 1, 10**15)
    elif fixed_raise is not None:
        raise ModelError("fixed_raise is only valid for fixed limit")
    actions = ["check"] if not to_call else ["fold"]
    if stack <= to_call:
        actions.append("all-in")
    elif can_raise:
        maximum = (pot + 2 * to_call if limit == "pl" else
                   to_call + fixed_raise if limit == "fl" else stack)
        if stack <= maximum:
            actions.append("all-in")
    return actions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.fixture.read_text(encoding="utf-8"))
        if data.get("schema") != "pe-restricted-actions/v1":
            raise ModelError("unsupported schema")
        seats = data["decisions"]
        if not isinstance(seats, list) or not 2 <= len(seats) <= 8:
            raise ModelError("two to eight independent decisions required")
        print(json.dumps({"schema": "pe-restricted-actions-result/v1",
                          "actions": [legal_actions(**seat) for seat in seats]}))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.exit(2, f"restricted actions: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
