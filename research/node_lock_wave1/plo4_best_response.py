"""Legal best responses in the restricted PLO4 control for #789.

The opponent follows the fixed per-combo policy in plo4_vector_control.
At each hero decision, action values are summed over the opponent's hidden
hands before choosing an action. Public histories and cards are observed.
"""
from fractions import Fraction as F
from collections import Counter
from functools import lru_cache
from itertools import combinations
import hashlib
import json

from .plo4_modes import TURNS, RIVERS
from .plo4_vector_control import HANDS
from .plo4 import FLOP

POT_BB = F(10)
SUNK_BB = F(5)


def rank_five(cards):
    """Independent five-card high ranking, ordered by category and kickers."""
    ranks = sorted(("23456789TJQKA".index(c[0]) + 2 for c in cards), reverse=True)
    counts = Counter(ranks)
    groups = sorted(((count, rank) for rank, count in counts.items()), reverse=True)
    flush = len({c[1] for c in cards}) == 1
    straight = (ranks[0] if len(counts) == 5 and ranks[0] - ranks[-1] == 4
                else 5 if ranks == [14, 5, 4, 3, 2] else 0)
    if flush and straight: return (8, straight)
    if groups[0][0] == 4: return (7, groups[0][1], groups[1][1])
    if [n for n, _ in groups] == [3, 2]: return (6, groups[0][1], groups[1][1])
    if flush: return (5, *ranks)
    if straight: return (4, straight)
    if groups[0][0] == 3: return (3, groups[0][1], *sorted((r for _, r in groups[1:]), reverse=True))
    if [n for n, _ in groups] == [2, 2, 1]:
        return (2, groups[0][1], groups[1][1], groups[2][1])
    if groups[0][0] == 2: return (1, groups[0][1], *sorted((r for _, r in groups[1:]), reverse=True))
    return (0, *ranks)


@lru_cache(maxsize=256)
def showdown(i, j, turn, river):
    board = (*FLOP, turn, river)
    def hand_rank(hole):
        return max(rank_five(h + b) for h in combinations(hole, 2)
                   for b in combinations(board, 3))
    a, b = hand_rank(HANDS[0][i]), hand_rank(HANDS[1][j])
    return F(1) if a > b else F(0) if a < b else F(1, 2)


def fixture_digest(locks, ip_policy):
    spec = {"flop": FLOP, "hands": HANDS, "turns": TURNS, "rivers": RIVERS,
            "pot_bb": str(POT_BB), "sunk_bb": str(SUNK_BB),
            "actions": "check_pot_fold_call_no_raise", "locks": list(map(str, locks)),
            "ip_policy": None if ip_policy is None else list(map(str, ip_policy)),
            "open_policy": ["1/4", "3/4"], "facing_policy": ["2/5", "3/5"]}
    return hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()



def _solve(locks, hero, hand, opponent_weights, enforce_lock, fixed_profile=False, ip_policy=None):
    """Return weighted utility and the root action values for one hero hand."""
    root_actions = []

    def close(street, pot, spent, history, turn, river, weights):
        if street == 2:
            total = F(0)
            for other, weight in enumerate(weights):
                i, j = (hand, other) if hero == 0 else (other, hand)
                oop = showdown(i, j, turn, river) * pot - spent[0] - SUNK_BB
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
            oop_fold = pot - spent[0] - SUNK_BB if actor == 1 else -spent[0] - SUNK_BB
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

    value = visit(0, 0, 0, 0, POT_BB, (F(0), F(0)), (), "", "", opponent_weights)
    return value, tuple(root_actions)


def best_response(locks=(F(4, 5), F(1, 5)), hero=0, enforce_lock=False, ip_policy=None):
    """Return net BB and per-hand root actions against the frozen opponent.

    enforce_lock restricts Hero to the specified policy at the OOP target.
    Elsewhere Hero is free. The IP has no locked decisions. An optional
    ip_policy specifies check/fold probabilities for open/facing-bet nodes
    on flop, turn and river, respectively.
    """
    locks = tuple(F(str(value)) for value in locks)
    if hero not in (0, 1) or len(locks) != 2 or any(p < 0 or p > 1 for p in locks):
        raise ValueError("hero must be 0 or 1 and locks must be two probabilities")
    if ip_policy is not None:
        ip_policy = tuple(map(F, ip_policy))
        if len(ip_policy) != 6 or any(p < 0 or p > 1 for p in ip_policy):
            raise ValueError("IP policy must contain six probabilities")
    results = [_solve(locks, hero, hand, (F(1, 2), F(1, 2)), enforce_lock,
                      ip_policy=ip_policy)
               for hand in range(2)]
    return {"fixture_sha256": fixture_digest(locks, ip_policy), "units": "net_bb",
            "certified_equilibrium": False, "hero": hero, "enforce_lock": enforce_lock,
            "value_bb": sum(value for value, _ in results) / 2,
            "root_action_values_by_hand_bb": [actions for _, actions in results]}


if __name__ == "__main__":
    import argparse
    from pathlib import Path
    import tempfile
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    output = args.output_dir or Path(tempfile.mkdtemp(prefix="plo4-best-response-"))
    output.mkdir(parents=True, exist_ok=True)
    artifact = output / "report.json"
    if artifact.exists():
        parser.error("report.json already exists")
    artifact.write_text(json.dumps({"tolerance": "exact rational", "responses": [
        best_response(hero=0, enforce_lock=True), best_response(hero=0),
        best_response(hero=1)]}, default=str, indent=2) + "\n")
    print(artifact)
