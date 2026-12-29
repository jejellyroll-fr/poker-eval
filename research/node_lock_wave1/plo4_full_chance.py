"""Exact full-deck chance for the fixed-policy two-by-two PLO4 control.

This is a fixed-profile value oracle, not an equilibrium solver. The betting
tree remains the check/pot/fold/call abstraction in the vector control.
"""
from collections import Counter
from fractions import Fraction as F
import hashlib
from itertools import product
import json

from .plo4 import DECK, FLOP, shares
from .plo4_vector_control import HANDS


def fixture_digest(locks):
    specification = {"schema": "plo4-full-chance-control/v1", "flop": FLOP,
                     "hands": HANDS, "prior": "uniform_disjoint_pairs",
                     "chance": "uniform_legal_ordered_turn_river",
                     "actions": "check_pot_fold_call_no_raise",
                     "policy": "check=1/4,3/4;fold=2/5,3/5",
                     "lock": "oop:check-check/check-check/check-bet:turn=2d",
                     "fold_probabilities": tuple(map(str, locks)),
                     "pot_bb": 10, "stacks": "unbounded_in_fixture", "rake": 0,
                     "utility": "net_bb_after_equal_5bb_sunk_contributions"}
    return hashlib.sha256(json.dumps(specification, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def deal_value(i, j, share, target_turn, locks, forced=None):
    """Evaluate one deal. Policies depend on the public line and own hand."""
    def close(street, pot, spent, history):
        if street == 2:
            return share * pot - spent[0] - 5
        return visit(street + 1, 0, 0, 0, pot, spent, history)

    def visit(street, actor, checks, owed, pot, spent, history):
        if owed:
            fold = pot - spent[0] - 5 if actor == 1 else -spent[0] - 5
            paid = list(spent)
            paid[actor] += owed
            q = (fold, close(street, pot + owed, tuple(paid), history + ("call",)))
        else:
            paid = list(spent)
            paid[actor] += pot
            check = (close(street, pot, spent, history + ("check",)) if checks else
                     visit(street, 1 - actor, 1, 0, pot, spent, history + ("check",)))
            bet = visit(street, 1 - actor, 0, pot, 2 * pot, tuple(paid), history + ("bet",))
            q = (check, bet)
        if street == 0 and not history and forced is not None:
            return q[forced]
        if actor == 0 and street == 2 and history == ("check",) * 5 + ("bet",) and target_turn:
            probability = locks[i]
        else:
            combo = i if actor == 0 else j
            probability = ((F(1, 4), F(3, 4)) if not owed else (F(2, 5), F(3, 5)))[combo]
        return probability * q[0] + (1 - probability) * q[1]

    return visit(0, 0, 0, 0, F(10), (F(0), F(0)), ())


def evaluate_full(locks=(F(4, 5), F(1, 5)), turns=None, rivers=None):
    """Uniform disjoint hands, then uniform legal ordered cards per street.

    Optional card subsets reproduce the older restricted control. Each pair's
    outcome counts are grouped by target-turn flag and showdown share.
    """
    locks = tuple(map(F, locks))
    if len(locks) != 2 or any(p < 0 or p > 1 for p in locks):
        raise ValueError("two fold probabilities in [0, 1] required")
    for subset in (turns, rivers):
        if subset is not None and (not subset or len(set(subset)) != len(subset) or
                                   any(card not in DECK for card in subset)):
            raise ValueError("invalid public card subset")
    root = F(0)
    root_by_hand = [[F(0), F(0)] for _ in range(2)]
    target_mass = F(0)
    target_reach = F(0)
    deals = 0
    counts = []
    for i, j in product(range(2), repeat=2):
        dead = set((*FLOP, *HANDS[0][i], *HANDS[1][j]))
        if len(dead) != 11:
            raise ValueError("control requires disjoint hands and flop")
        legal_turns = [c for c in (turns if turns is not None else DECK) if c not in dead]
        if not legal_turns:
            raise ValueError("no legal turns")
        grouped = Counter()
        for turn in legal_turns:
            legal_rivers = [c for c in (rivers if rivers is not None else DECK) if c not in dead and c != turn]
            if not legal_rivers:
                raise ValueError("no legal rivers")
            for river in legal_rivers:
                share = shares(HANDS[0][i], HANDS[1][j], (*FLOP, turn, river))
                mass = F(1, len(legal_turns) * len(legal_rivers))
                grouped[turn == "2d", share] += mass
                if turn == "2d":
                    target_mass += mass / 4
                    check0 = (F(1, 4), F(3, 4))[i]
                    check1 = (F(1, 4), F(3, 4))[j]
                    target_reach += mass * check0 ** 3 * check1 ** 2 * (1 - check1) / 4
                deals += 1
        counts.append(len(legal_turns))
        for (target, share), mass in grouped.items():
            root += mass * deal_value(i, j, share, target, locks) / 4
            for action in range(2):
                root_by_hand[i][action] += mass * deal_value(i, j, share, target, locks, action) / 2
    return {"root_oop_ev_bb": root, "root_action_values_by_oop_hand_bb": root_by_hand,
            "ordered_deals": deals, "turn_counts_by_pair": counts,
            "target_turn_chance": target_mass, "target_decision_reach": target_reach,
            "fixture_sha256": fixture_digest(locks)}


if __name__ == "__main__":
    print(json.dumps({"scope": "fixed profile, full deck, restricted betting",
                      "results": evaluate_full()}, default=str, indent=2))
