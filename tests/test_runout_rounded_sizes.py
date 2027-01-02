"""Synthetic checks for explicitly rounded ordered-river sizes."""
from dataclasses import replace

import pytest

from research.runout_locks.selector import Action, RoundedAction, _action, _port_action


@pytest.mark.parametrize("pot,step,expected", [(101, 5, 50), (99, 5, 45), (100, 5, 50),
                                                (101, 1, 50), (103, 10, 50)])
def test_pot_bet_rounds_down_to_declared_chip(pot, step, expected):
    action = RoundedAction("BB", "river", "bet:0.5pot", "bet", expected, pot,
                           rounding_chip=step)
    _action(action)
    _port_action(action)
    with pytest.raises(ValueError, match="amount differs"):
        _port_action(replace(action, amount=expected + 1))


def test_raise_by_rounds_increment_after_call():
    # Pot after calling is 153. Half is 76.5, rounded down to 75.
    action = RoundedAction("BB", "river", "raise_by:0.5pot", "raise", 105, 123,
                           to_call=30, committed=12, rounding_chip=5)
    _action(action)
    _port_action(action)
    with pytest.raises(ValueError, match="amount differs"):
        _port_action(replace(action, amount=106))
    _port_action(Action("BB", "river", "raise_by:0.5pot", "raise", 105, 120,
                        to_call=30, committed=12))


@pytest.mark.parametrize("step", [None, 0, -1, True, 0.5])
def test_rounding_requires_positive_integer_step(step):
    with pytest.raises(ValueError, match="positive integer"):
        _port_action(RoundedAction("BB", "river", "bet:1pot", "bet", 100, 100,
                                   rounding_chip=step))


def test_rounding_cannot_change_exact_chip_or_all_in_descriptors():
    with pytest.raises(ValueError, match="rounding requires"):
        _port_action(RoundedAction("BB", "river", "bet:50chips", "bet", 50, 100,
                                   rounding_chip=5))
    with pytest.raises(ValueError, match="amount differs"):
        _port_action(Action("BB", "river", "bet:0.5pot", "bet", 50, 101))
