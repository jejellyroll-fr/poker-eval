"""Compute decision reach from declared conditional action probabilities."""
from fractions import Fraction

from .report import _cards


def path_reach(entries, prefix, ordered):
    """Return conditional path probabilities keyed by card or ordered pair.

    Each entry describes one private deal and public runout. Probabilities
    condition on the preceding actions and the supplied public information.
    Chance is intentionally excluded.
    """
    if not isinstance(entries, list):
        raise ValueError("action paths must be a list")
    result = {}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"cards", "actions"}:
            raise ValueError("invalid action path entry")
        cards = _cards(entry["cards"])
        if len(cards) != (2 if ordered else 1):
            raise ValueError("incorrect action path card count")
        key = cards if ordered else cards[0]
        if key in result:
            raise ValueError("duplicate action path")
        actions = entry["actions"]
        if not isinstance(actions, list) or len(actions) != len(prefix):
            raise ValueError("action path length differs from decision prefix")
        reach = Fraction(1)
        for action, (seat, name) in zip(actions, prefix):
            if (not isinstance(action, dict) or set(action) != {"seat", "action", "probability"}
                    or type(action["seat"]) is not int or action["seat"] != seat
                    or action["action"] != name):
                raise ValueError("action path differs from decision prefix")
            value = action["probability"]
            if type(value) not in (int, float, str, Fraction):
                raise ValueError("invalid action probability")
            try:
                probability = Fraction(str(value)) if isinstance(value, float) else Fraction(value)
            except (ValueError, ZeroDivisionError, OverflowError) as error:
                raise ValueError("invalid action probability") from error
            if not 0 <= probability <= 1:
                raise ValueError("invalid action probability")
            reach *= probability
        result[key] = reach
    return result
