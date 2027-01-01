"""Full-deck legal responses to the fixed PLO4 control profile.

Public chance is enumerated before betting, but response information keys
contain only the acting hand and public cards revealed at that street.
"""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
from itertools import product

from .plo4 import DECK, FLOP, shares
from .plo4_full_chance import POT_BB, STACK_BB, SUNK_BB
from .plo4_vector_control import HANDS

LOCK = (0.8, 0.2)
HISTORY = ("check",) * 5 + ("bet_pot",)
TOL = 1e-8


def tree(street=0, actor=0, checks=0, owed=0, pot=10, spent=(0, 0), history=(),
         stack_bb=STACK_BB):
    """Compile the same no-raise betting tree as the native vector control."""
    def close(next_pot, next_spent, next_history):
        if street == 2:
            return ("terminal", next_pot, -next_spent[0] - SUNK_BB)
        return tree(street + 1, 0, 0, 0, next_pot, next_spent, next_history, stack_bb)

    if owed:
        fold = pot - spent[0] - SUNK_BB if actor == 1 else -spent[0] - SUNK_BB
        paid = list(spent)
        paid[actor] += owed
        return ("decision", actor, street, history, ("fold", "call"),
                (("terminal", 0, fold),
                 close(pot + owed, tuple(paid), history + ("call",))))
    check = (close(pot, spent, history + ("check",)) if checks else
             tree(street, 1 - actor, 1, 0, pot, spent, history + ("check",), stack_bb))
    size = min(pot, stack_bb - spent[actor], stack_bb - spent[1 - actor])
    if size <= 0:
        return check
    paid = list(spent)
    paid[actor] += size
    bet = tree(street, 1 - actor, 0, size, pot + size, tuple(paid), history + ("bet_pot",), stack_bb)
    return ("decision", actor, street, history, ("check", "bet_pot"), (check, bet))


def deals_for(turns=None, rivers=None, hands=None):
    hands = HANDS if hands is None else hands
    if len(hands) != 2 or any(len(seat) != 2 for seat in hands):
        raise ValueError("two hands per seat required")
    for subset in (turns, rivers):
        if subset is not None and (not subset or len(set(subset)) != len(subset)
                                   or any(c not in DECK for c in subset)):
            raise ValueError("invalid public card subset")
    deals = []
    for i, j in product(range(2), repeat=2):
        dead = set((*FLOP, *hands[0][i], *hands[1][j]))
        if len(dead) != 11:
            raise ValueError("overlapping private cards")
        ts = [c for c in (turns or DECK) if c not in dead]
        if not ts:
            raise ValueError("no legal turn")
        for t in ts:
            rs = [c for c in (rivers or DECK) if c not in dead and c != t]
            if not rs:
                raise ValueError("no legal river")
            weight = 1 / (4 * len(ts) * len(rs))
            for r in rs:
                deals.append((i, j, t, r, float(shares(hands[0][i], hands[1][j],
                                                        (*FLOP, t, r))), weight))
    return deals


def choose(values, weights, keys, player):
    """Choose one action per information set, before seeing hidden cards."""
    sums = {}
    for key, weight, a, b in zip(keys, weights, *values):
        entry = sums.setdefault(key, [0., 0.])
        entry[0] += weight * a
        entry[1] += weight * b
    return {key: int((b > a) if player == 0 else (b < a))
            for key, (a, b) in sums.items()}


def response(deals, player=None, locked=True, lock=LOCK, include_policy=False,
             frozen_policy=None, metrics=None, uniform=False, stack_bb=STACK_BB):
    """Evaluate the declared profile, optionally with a uniform non-lock policy.

    The default retains the original two-hand control. In uniform mode the
    opponent is uniform, and the locked OOP profile takes action 0 outside
    the target river. At the target, combo 0 remains free and the other
    combos follow the supplied mixed policy. This is the native BR control.
    """
    if player not in (None, 0, 1) or len(lock) != (4 if uniform else 2) or any(not 0 <= p <= 1 for p in lock):
        raise ValueError("invalid response specification")
    policy = {}
    root_weights = [d[5] for d in deals]
    if not deals or abs(sum(root_weights) - 1) > TOL:
        raise ValueError("invalid chance mass")

    def visit(node, weights):
        if node[0] == "terminal":
            _, scale, offset = node
            return [scale * d[4] + offset for d in deals]
        _, actor, street, history, actions, children = node
        if metrics is not None and actor == 0 and street == 2 and history == HISTORY:
            metrics["target_reach"] = sum(w for w, d in zip(weights, deals) if d[2] == "2d")
        keys = [(actor, d[actor], d[2] if street >= 1 else "",
                 d[3] if street >= 2 else "") for d in deals]
        # This node has a single public betting history. The information key
        # includes it when recording the policy.
        probs = []
        for d in deals:
            if locked and actor == 0 and street == 2 and history == HISTORY and d[2] == "2d":
                p = float(lock[d[0]])
            elif uniform and locked and actor == 0:
                p = 1.0
            else:
                p = 0.5 if uniform else ((0.4, 0.6) if actions[0] == "fold" else (0.25, 0.75))[d[actor]]
            probs.append(p)
        if actor == player and frozen_policy is None:
            # Only fixed lock rows affect the responder's counterfactual reach.
            forced = [locked and actor == 0 and
                      ((uniform and not (street == 2 and history == HISTORY
                                          and d[2] == "2d" and d[0] == 0)) or
                       (not uniform and street == 2 and history == HISTORY and d[2] == "2d"))
                      for d in deals]
            children_values = [
                visit(child, [w * ((p if action == 0 else 1 - p) if force else 1)
                              for w, p, force in zip(weights, probs, forced)])
                for action, child in enumerate(children)]
            selected = choose(children_values, weights, keys, actor)
        else:
            forced = [False] * len(deals)
            if actor == player and frozen_policy is not None:
                probs = [frozen_policy[(actor, key[1], history, key[2], key[3])]
                         for key in keys]
                if any(not 0 <= p <= 1 for p in probs):
                    raise ValueError("invalid frozen response probability")
            children_values = [
                visit(child, [w * (p if action == 0 else 1 - p)
                              for w, p in zip(weights, probs)])
                for action, child in enumerate(children)]
            selected = None
        if metrics is not None and street == 0 and not history:
            metrics["root_action_values_by_oop_hand_bb"] = [
                [sum(w * v for w, v, d in zip(root_weights, child, deals) if d[0] == hand)
                 / sum(w for w, d in zip(root_weights, deals) if d[0] == hand)
                 for child in children_values] for hand in range(2)]
        result = []
        for n, (key, p) in enumerate(zip(keys, probs)):
            if actor == player and selected is not None and not forced[n]:
                action = selected[key]
                result.append(children_values[action][n])
                probability = float(action == 0)
            else:
                result.append(p * children_values[0][n] + (1 - p) * children_values[1][n])
                probability = p
            if include_policy and actor == player:
                full_key = (actor, key[1], history, key[2], key[3])
                policy[full_key] = probability
        return result

    values = visit(tree(stack_bb=stack_bb), root_weights)
    root = sum(w * v for w, v in zip(root_weights, values))
    return root, policy


def report(turns=None, rivers=None):
    deals = deals_for(turns, rivers)
    a, _ = response(deals, locked=False)
    fixed_metrics = {}
    b, _ = response(deals, locked=True, metrics=fixed_metrics)
    br0, free_policy = response(deals, 0, locked=False, include_policy=True)
    br1a, _ = response(deals, 1, locked=False)
    legal0, legal_policy = response(deals, 0, locked=True, include_policy=True)
    br1b, _ = response(deals, 1, locked=True)
    response_metrics = {}
    replay_free, _ = response(deals, 0, locked=True, frozen_policy=free_policy,
                              metrics=response_metrics)
    replay_legal, _ = response(deals, 0, locked=True, frozen_policy=legal_policy)
    if abs(replay_free - br0) > TOL or abs(replay_legal - legal0) > TOL:
        raise ArithmeticError("frozen response replay mismatch")
    if br0 + TOL < a or legal0 + TOL < b or br1a > a + TOL or br1b > b + TOL:
        raise ArithmeticError("best response worse than the fixed profile")
    spec = {"flop": FLOP, "hands": HANDS, "turns": turns or "full_deck",
            "rivers": rivers or "full_deck", "lock": LOCK, "tree": "check_pot_fold_call",
            "prior": "uniform_disjoint_pairs", "pot_bb": str(POT_BB), "rake": 0,
            "stacks_behind_bb": [str(STACK_BB)] * 2, "sunk_bb": str(SUNK_BB),
            "profile": "open_check=1/4,3/4;facing_fold=2/5,3/5",
            "lock_history": HISTORY, "lock_turn": "2d",
            "utility": "net_bb_after_equal_5bb_sunk_contributions"}
    digest = hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"schema": "plo4-full-deck-fixed-response/v1", "fixture_sha256": digest,
            "specification": spec, "ordered_deals": len(deals), "tolerance_bb": TOL,
            "fixed_profile_ev_oop_bb": {"unlocked": a, "locked": b},
            "unrestricted_deviation_gain_bb": {"unlocked": [br0 - a, a - br1a],
                                               "locked": [br0 - b, b - br1b]},
            "locked_admissible_oop_gain_bb": legal0 - b,
            "locked_profile_target_reach": fixed_metrics["target_reach"],
            "free_oop_response_target_reach": response_metrics["target_reach"],
            "free_oop_root_action_values_bb": response_metrics["root_action_values_by_oop_hand_bb"],
            "response_policy_information_sets": {"free_oop": len(free_policy),
                                                 "locked_oop": len(legal_policy)},
            "arithmetic": "float64; exact enumeration of declared chance support",
            "scope": "full public chance, two private hands per seat, fixed opponent and restricted betting",
            "equilibrium_certified": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    output = args.output_dir or Path(tempfile.mkdtemp(prefix="plo4-full-response-"))
    output.mkdir(parents=True, exist_ok=True)
    artifact = output / "report.json"
    if artifact.exists():
        parser.error("report.json already exists")
    try:
        result = report()
        result["status"] = "ok"
    except (ValueError, ArithmeticError) as error:
        result = {"status": "refused", "reason": str(error)}
    artifact.write_text(json.dumps(result, indent=2, default=str) + "\n")
    print(artifact)
    raise SystemExit(0 if result["status"] == "ok" else 2)
