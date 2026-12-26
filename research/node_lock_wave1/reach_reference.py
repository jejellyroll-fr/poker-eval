"""Exact, finite, two-player zero-sum reference for reach and policy evaluation.

Utilities are incremental BB to player 0. Chance and policies are rational.
Repeated information-set names force a common action distribution. This
reference enumerates deterministic policies and only solves games with a pure
saddle after the supplied behavioral locks. It refuses other games.
"""
from dataclasses import dataclass
from fractions import Fraction as F
from itertools import product
import json


@dataclass(frozen=True)
class Leaf:
    value: F


@dataclass(frozen=True)
class Chance:
    probabilities: tuple
    children: tuple


@dataclass(frozen=True)
class Decision:
    player: int
    key: str
    actions: tuple
    children: tuple


def leaf(value):
    return Leaf(F(value))


def decision(player, key, actions, *children):
    return Decision(player, key, tuple(actions), children)


def chance(probabilities, *children):
    return Chance(tuple(map(F, probabilities)), children)


def check_distribution(probabilities, size):
    if len(probabilities) != size or any(p < 0 for p in probabilities) or sum(probabilities) != 1:
        raise ValueError("invalid probability distribution")


def information_sets(root):
    infos = {}

    def visit(node, path):
        if isinstance(node, Leaf):
            return
        if isinstance(node, Chance):
            check_distribution(node.probabilities, len(node.children))
        else:
            if node.player not in (0, 1) or len(node.actions) != len(node.children):
                raise ValueError("invalid decision")
            if node.key in path:
                raise ValueError("repeated information set on a path")
            signature = (node.player, node.actions)
            if infos.setdefault(node.key, signature) != signature:
                raise ValueError("inconsistent information set")
            path = path | {node.key}
        for child in node.children:
            visit(child, path)

    visit(root, set())
    return infos


def validate(root, policy):
    infos = information_sets(root)
    if set(policy) != set(infos):
        raise ValueError("policy must cover exactly the information sets")
    for key, (_, actions) in infos.items():
        check_distribution(policy[key], len(actions))
    return infos


def utility(node, policy):
    if isinstance(node, Leaf):
        return node.value
    probabilities = node.probabilities if isinstance(node, Chance) else policy[node.key]
    return sum((p * utility(c, policy) for p, c in zip(probabilities, node.children)), F(0))


def evaluate(root, policy):
    validate(root, policy)
    return utility(root, policy)


def measure(root, policy):
    """Own reach, counterfactual reach, and action utilities at each information set.

    Counterfactual reach excludes the acting player's reach. Conditional
    utilities are undefined when counterfactual reach is zero. Terminal mass
    is computed separately from the value recursion.
    """
    infos = validate(root, policy)
    rows = {k: {"reach": F(0), "cf_reach": F(0), "weighted": [F(0)] * len(a), "histories": []}
            for k, (_, a) in infos.items()}
    terminal_mass = F(0)

    def visit(node, r0, r1, c, path=()):
        nonlocal terminal_mass
        if isinstance(node, Leaf):
            terminal_mass += r0 * r1 * c
            return
        if isinstance(node, Chance):
            for index, (p, child) in enumerate(zip(node.probabilities, node.children)):
                visit(child, r0, r1, c * p, path + ("chance:" + str(index),))
            return
        row = rows[node.key]
        cf = c * (r1 if node.player == 0 else r0)
        row["reach"] += r0 * r1 * c
        row["cf_reach"] += cf
        row["histories"].append({"path": path, "player0": r0, "player1": r1,
                                  "chance": c, "joint": r0 * r1 * c})
        for i, (p, child) in enumerate(zip(policy[node.key], node.children)):
            # All reported values use player 0's utility, including player 1 nodes.
            row["weighted"][i] += cf * utility(child, policy)
            visit(child, r0 * p if node.player == 0 else r0,
                  r1 * p if node.player == 1 else r1, c, path + (node.key + ":" + str(i),))

    visit(root, F(1), F(1), F(1))
    for row in rows.values():
        cf = row["cf_reach"]
        weighted = row.pop("weighted")
        row["conditional_actions"] = tuple(v / cf for v in weighted) if cf else None
        row["counterfactual_actions"] = tuple(weighted) if cf else None
    return {"root": utility(root, policy), "terminal_mass": terminal_mass, "infosets": rows}


def policies(infos, player, locks):
    free = [(k, actions) for k, (p, actions) in sorted(infos.items())
            if p == player and k not in locks]
    size = 1
    for _, actions in free:
        size *= len(actions)
    if size > 4096:
        raise ValueError("too many pure policies")
    for choices in product(*(range(len(actions)) for _, actions in free)):
        yield {key: tuple(F(i == selected) for i in range(len(actions)))
               for (key, actions), selected in zip(free, choices)}


def saddle(root, locks=None):
    """Return exact pure-policy saddle value and one complete profile."""
    locks = dict(locks or {})
    infos = information_sets(root)
    for k, probs in locks.items():
        if k not in infos:
            raise ValueError("unknown lock")
        check_distribution(probs, len(infos[k][1]))
    p0, p1 = (list(policies(infos, p, locks)) for p in (0, 1))
    matrix = [[utility(root, a | b | locks) for b in p1] for a in p0]
    lower = max(map(min, matrix))
    upper = min(max(row[j] for row in matrix) for j in range(len(p1)))
    if lower != upper:
        raise ValueError("mixed saddle required")
    i = next(i for i, row in enumerate(matrix) if min(row) == lower)
    j = next(j for j in range(len(p1)) if max(row[j] for row in matrix) == upper)
    return lower, p0[i] | p1[j] | locks


def deviation_gains(root, profile, locks=None):
    """Root improvement from each player's legal unilateral deviation."""
    locks = dict(locks or {})
    infos = validate(root, profile)
    if any(profile[k] != v for k, v in locks.items()):
        raise ValueError("profile violates lock")
    base = utility(root, profile)
    out = []
    for player in (0, 1):
        outcomes = [utility(root, profile | alternative | locks)
                    for alternative in policies(infos, player, locks)]
        out.append(max(outcomes) - base if player == 0 else base - min(outcomes))
    return tuple(out)


def avoidance_game():
    response = decision(1, "river-response", ("fold", "call"), leaf(10), leaf(-10))
    river = decision(0, "river", ("check", "bluff"), leaf(0), response)
    turn = decision(1, "turn-route", ("avoid", "continue"), leaf(4), river)
    return decision(0, "flop", ("take", "continue"), leaf(3), turn)


def mode_experiment():
    root = avoidance_game()
    river_lock = {"river-response": (F(4, 5), F(1, 5))}
    modes = {"A": {}, "B": river_lock,
             "C": river_lock | {"turn-route": (F(1, 2), F(1, 2))}}
    out = {}
    for mode, locks in modes.items():
        value, profile = saddle(root, locks)
        out[mode] = {"value": value, "profile": profile,
                     "measure": measure(root, profile),
                     "admissible_gains": deviation_gains(root, profile, locks),
                     "unrestricted_gains": deviation_gains(root, profile)}
    # Evaluate C's selected legal Hero policy under an independently specified
    # actual opponent. The actual river folds 40%, and always continues.
    actual = {"river-response": (F(2, 5), F(3, 5)), "turn-route": (F(0), F(1))}
    chosen = out["C"]["profile"] | actual
    true_value = evaluate(root, chosen)
    best_value, _ = saddle(root, actual)
    out["misspecification"] = {"true_value": true_value, "best_value": best_value,
                               "cost": best_value - true_value}
    return out


def texture_game(folds, reveal=True, weights=(F(1, 5), F(4, 5))):
    branches = []
    for i, fold in enumerate(folds):
        response = chance((fold, 1 - fold), leaf(10), leaf(-10))
        branches.append(decision(0, "river-" + str(i) if reveal else "river",
                                 ("check", "bluff"), leaf(0), response))
    return chance(weights, *branches)


def texture_experiment():
    out = {}
    for name, folds in {"uniform": (F(4, 5), F(4, 5)),
                        "heterogeneous": (F(2, 5), F(9, 10))}.items():
        value, profile = saddle(texture_game(folds))
        hidden, _ = saddle(texture_game(folds, reveal=False))
        out[name] = {"pooled_fold": F(1, 5) * folds[0] + F(4, 5) * folds[1],
                     "bluff_values": tuple(20 * f - 10 for f in folds),
                     "always_bluff": sum(w * (20 * f - 10)
                                         for w, f in zip((F(1, 5), F(4, 5)), folds)),
                     "observed": value, "hidden": hidden,
                     "conditioning_gain": value - hidden, "profile": profile}
    return out


def selection_experiment():
    """Two public classes, separate arrival and opportunity gates.

    All gates are chance here to isolate selection from strategic adaptation.
    The two policies share these gates. A bet is observed only when Hero
    chooses bluff; the reference distribution is fixed at the initial 1:4.
    """
    weights = (F(1, 5), F(4, 5))
    arrival = (F(1), F(1, 2))
    opportunity = (F(1, 2), F(1))
    bet = (F(0), F(1))
    folds = (F(2, 5), F(9, 10))
    def normalized(xs):
        total = sum(xs)
        return tuple(x / total for x in xs) if total else None
    arrived = tuple(w * a for w, a in zip(weights, arrival))
    opportunities = tuple(a * o for a, o in zip(arrived, opportunity))
    bets = tuple(o * b for o, b in zip(opportunities, bet))
    values = tuple(20 * f - 10 for f in folds)
    return {"arrival_mass": sum(arrived), "opportunity_mass": sum(opportunities),
            "bet_mass": sum(bets), "class_given_arrival": normalized(arrived),
            "class_given_opportunity": normalized(opportunities),
            "class_given_bet": normalized(bets),
            "own_bet_conditional_value": sum(b * v for b, v in zip(bets, values)) / sum(bets),
            "common_bluff_value": sum(w * v for w, v in zip(weights, values)),
            "root_value": sum(b * v for b, v in zip(bets, values))}



def range_selection_experiment():
    """Private hand posterior after an action, with an explicit blocker.

    Hero H1/H2 prior weights are 1:1, Villain V1/V2 weights 1:3.
    H2 and V2 share a card and cannot coexist. The action likelihood
    depends only on Villain's hand, so conditioning changes Hero's range.
    """
    heroes = (("As", "Ks"), ("Qh", "Jh"))
    villains = (("2c", "3c"), ("Jh", "4d"))
    hweights, vweights = (F(1), F(1)), (F(1), F(3))
    likelihoods = (F(1, 4), F(3, 4))
    joint = [[hw * vw if len(set(h + v)) == 4 else F(0)
              for v, vw in zip(villains, vweights)]
             for h, hw in zip(heroes, hweights)]
    total = sum(map(sum, joint))
    prior_h = tuple(sum(row) / total for row in joint)
    prior_v = tuple(sum(row[j] for row in joint) / total for j in range(2))
    selected = [[mass * likelihoods[j] for j, mass in enumerate(row)] for row in joint]
    action_mass = sum(map(sum, selected))
    post_h = tuple(sum(row) / action_mass for row in selected)
    post_v = tuple(sum(row[j] for row in selected) / action_mass for j in range(2))
    return {"compatible_pairs": sum(mass > 0 for row in joint for mass in row),
            "prior_hero": prior_h, "prior_villain": prior_v, "action_mass": action_mass / total,
            "posterior_hero": post_h, "posterior_villain": post_v,
            "terminal_mass": sum(prior_h), "posterior_mass": sum(post_h)}

def jsonable(value):
    if isinstance(value, F):
        return str(value)
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [jsonable(v) for v in value]
    return value


if __name__ == "__main__":
    print(json.dumps(jsonable({"modes": mode_experiment(),
                               "textures": texture_experiment(),
                               "selection": selection_experiment(),
                               "private_range_selection": range_selection_experiment()}), indent=2))
