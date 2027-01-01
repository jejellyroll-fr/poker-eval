"""Initialize a postflop-only bomb pot with an explicit capped ante."""

from settlement import ModelError, integer


def bomb_pot_start(stacks, button, ante):
    """Return chip accounting and clockwise flop action order.

    Every seat posts the same ante, capped at its stack. No blinds are posted.
    All-in seats remain eligible for showdown and are skipped for betting.
    Betting is unnecessary when fewer than two seats retain chips.
    """
    if not isinstance(stacks, list) or not 2 <= len(stacks) <= 8:
        raise ModelError("two to eight stacks required")
    stacks = [integer(s, "stack", 1, 10**15) for s in stacks]
    button = integer(button, "button", 0, len(stacks) - 1)
    ante = integer(ante, "ante", 1, 10**15)
    posted = [min(stack, ante) for stack in stacks]
    remaining = [stack - paid for stack, paid in zip(stacks, posted)]
    order = [(button + offset) % len(stacks) for offset in range(1, len(stacks) + 1)
             if remaining[(button + offset) % len(stacks)] > 0]
    return {"remaining": remaining, "contributions": posted, "pot": sum(posted),
            "action_order": order if len(order) >= 2 else [],
            "all_in": [p for p, stack in enumerate(remaining) if not stack]}
