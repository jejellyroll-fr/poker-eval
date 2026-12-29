"""Legal best responses in the restricted PLO4 control for #789.

The opponent follows the fixed per-combo policy in plo4_vector_control.
At each hero decision, action values are summed over the opponent's hidden
hands before choosing an action. Public histories and cards are observed.
"""
from fractions import Fraction as F

from .plo4_modes import TURNS, RIVERS
from .plo4_vector_control import share


def _solve(locks, hero, hand, opponent_weights, enforce_lock, fixed_profile=False, ip_policy=None):
    """Return weighted utility and the root action values for one hero hand."""
    root_actions = []

    def close(street, pot, spent, history, turn, river, weights):
        if street == 2:
            total = F(0)
            for other, weight in enumerate(weights):
                i, j = (hand, other) if hero == 0 else (other, hand)
                oop = share(i, j, turn, river) * pot - spent[0] - 5
                total += weight * (oop if hero == 0 else -oop)
            return total
        cards = TURNS if street == 0 else RIVERS
        return sum(visit(street + 1, 0, 0, 0, pot, spent, history,
                         card if street == 0 else turn,
                         card if street == 1 else river, weights)
                   for card in cards) / len(cards)

    def visit(street, actor, checks, owed, pot, spent, history, turn, river, weights):
        if not any(weights):
            return F(0)
        if owed:
            oop_fold = pot - spent[0] - 5 if actor == 1 else -spent[0] - 5
            fold = oop_fold if hero == 0 else -oop_fold
            paid = list(spent)
            paid[actor] += owed
            children = (lambda w: sum(w) * fold,
                        lambda w: close(street, pot + owed, tuple(paid),
                                        history + ("call",), turn, river, w))
        else:
            paid = list(spent)
            paid[actor] += pot
            check = (lambda w: close(street, pot, spent, history + ("check",), turn, river, w)
                     if checks else visit(street, 1 - actor, 1, 0, pot, spent,
                                          history + ("check",), turn, river, w))
            bet = lambda w: visit(street, 1 - actor, 0, pot, 2 * pot, tuple(paid),
                                  history + ("bet",), turn, river, w)
            children = (check, bet)

        target = (actor == 0 and street == 2 and turn == "2d" and
                  history == ("check",) * 5 + ("bet",))
        probabilities = locks if target else ((F(2, 5), F(3, 5)) if owed else
                                              (F(1, 4), F(3, 4)))
        if ip_policy is not None and actor == 1:
            p = ip_policy[2 * street + int(bool(owed))]
            probabilities = (p, p)
        if actor == hero:
            values = tuple(child(weights) for child in children)
            if street == 0 and not history:
                root_actions.extend(values)
            if fixed_profile or (target and enforce_lock):
                p = probabilities[hand]
                return p * values[0] + (1 - p) * values[1]
            return max(values)
        return sum(child(tuple(w * (probabilities[k] if action == 0 else 1 - probabilities[k])
                               for k, w in enumerate(weights)))
                   for action, child in enumerate(children))

    value = visit(0, 0, 0, 0, F(10), (F(0), F(0)), (), "", "", opponent_weights)
    return value, tuple(root_actions)


def best_response(locks=(F(4, 5), F(1, 5)), hero=0, enforce_lock=False, ip_policy=None):
    """Return net BB and per-hand root actions against the frozen opponent.

    enforce_lock restricts Hero to the specified policy at the OOP target.
    Elsewhere Hero is free. The IP has no locked decisions. An optional
    ip_policy specifies check/fold probabilities for open/facing-bet nodes
    on flop, turn and river, respectively.
    """
    locks = tuple(map(F, locks))
    if hero not in (0, 1) or len(locks) != 2 or any(p < 0 or p > 1 for p in locks):
        raise ValueError("hero must be 0 or 1 and locks must be two probabilities")
    if ip_policy is not None:
        ip_policy = tuple(map(F, ip_policy))
        if len(ip_policy) != 6 or any(p < 0 or p > 1 for p in ip_policy):
            raise ValueError("IP policy must contain six probabilities")
    results = [_solve(locks, hero, hand, (F(1, 2), F(1, 2)), enforce_lock,
                      ip_policy=ip_policy)
               for hand in range(2)]
    return {"hero": hero, "enforce_lock": enforce_lock,
            "value_bb": sum(value for value, _ in results) / 2,
            "root_action_values_by_hand_bb": [actions for _, actions in results]}


if __name__ == "__main__":
    import json
    print(json.dumps([best_response(hero=0, enforce_lock=True),
                      best_response(hero=0), best_response(hero=1)], default=str, indent=2))
