"""Bounded card-only CGAR on the existing weighted PLO4 river game."""
import hashlib
import json
import math
import random
import time

from research.cd_cfr.plo_river_campaign import fixture, traversal, exact_gap
from pathlib import Path

SPOTS = Path(__file__).resolve().parents[2] / "benchmarks/baseline/pe_plo4_time_to_target_spots.json"
NAMES = ("k9_certified", "a7_dry", "qj_wet")


def load_game(name, hands=6):
    if name not in NAMES or not 4 <= hands <= 16:
        raise ValueError("unsupported bounded fixture")
    spot = next(s for s in json.loads(SPOTS.read_text())["spots"] if s["id"] == name)
    return fixture(spot, hands=hands)


def identity(game):
    return hashlib.sha256(json.dumps(game["identity"], sort_keys=True).encode()).hexdigest()


def values(game, p):
    """Conditional action values and counterfactual mass for each information set."""
    n = game["hands"]
    if len(p) != 4*n or any(not 0 <= v <= 1 for v in p):
        raise ValueError("invalid policy")
    half, bet = float(game["half"]), float(game["bet"])
    sums = [[0., 0., 0.] for _ in p]
    def add(k, w, a, b):
        sums[k][0] += w*a
        sums[k][1] += w*b
        sums[k][2] += w
    for i, j, weight, sign in game["pairs"]:
        q = weight/game["mass"]
        x, y, z, v = p[i], p[n+j], p[2*n+i], p[3*n+j]
        show, called = sign*half, sign*(half+bet)
        after = (1-z)*-half + z*called
        add(i, q, (1-y)*show + y*after, (1-v)*half + v*called)
        add(n+j, q*(1-x), -show, -after)
        add(2*n+i, q*y, -half, called)
        add(3*n+j, q*x, -half, -called)
    return [(a/w, b/w, w) if w else (0., 0., 0.) for a,b,w in sums]


def initial_mapping(game, buckets=2):
    n = game["hands"]
    if not 1 <= buckets <= n:
        raise ValueError("invalid bucket count")
    equity = [[0., 0.] for _ in range(2*n)]
    for i,j,w,sign in game["pairs"]:
        share = (sign+1)/2
        equity[i][0] += w*share; equity[i][1] += w
        equity[n+j][0] += w*(1-share); equity[n+j][1] += w
    maps = []
    for p in (0, 1):
        order = sorted(range(n), key=lambda i: (equity[p*n+i][0]/equity[p*n+i][1]
                      if equity[p*n+i][1] else -1, i))
        m = [0]*n
        for rank, i in enumerate(order):
            m[i] = rank*buckets//n
        maps.append(m)
    return maps


def validate_mapping(game, mapping):
    n = game["hands"]
    if len(mapping) != 2 or any(len(m) != n or any(type(b) is not int or b < 0 for b in m)
                               for m in mapping):
        raise ValueError("mapping must cover every original hand")
    for m in mapping:
        if set(m) != set(range(max(m)+1)):
            raise ValueError("bucket identifiers must be contiguous")


def lift(game, mapping, probs):
    validate_mapping(game, mapping)
    n = game["hands"]
    out = []
    for block, seat in enumerate((0, 1, 0, 1)):
        for i in range(n):
            key = (block, mapping[seat][i])
            if key not in probs or not 0 <= probs[key] <= 1:
                raise ValueError("missing or invalid abstract policy")
            out.append(probs[key])
    return out


def solve(game, mapping, rounds=200):
    validate_mapping(game, mapping)
    if type(rounds) is not int or rounds < 1:
        raise ValueError("invalid horizon")
    n = game["hands"]
    seats = (0, 1, 0, 1)
    keys = [(block, b) for block, seat in enumerate(seats) for b in sorted(set(mapping[seat]))]
    regrets = {k: [0., 0.] for k in keys}
    averages = {k: [0., 0.] for k in keys}
    def policy():
        result = {}
        for k, r in regrets.items():
            a, b = max(0., r[0]), max(0., r[1])
            result[k] = b/(a+b) if a+b else .5
        return result
    for _ in range(rounds):
        probs = policy()
        p = lift(game, mapping, probs)
        delta = traversal(game, p)
        grouped = dict.fromkeys(keys, 0.)
        for block, seat in enumerate(seats):
            for i, b in enumerate(mapping[seat]):
                grouped[block,b] += delta[block*n+i]
        for (block, b), d in grouped.items():
            key = block, b
            prob = probs[key]
            own = 1-probs[0,b] if block == 2 else 1.
            averages[key][0] += own*(1-prob)
            averages[key][1] += own*prob
            regrets[key][0] -= prob*d
            regrets[key][1] += (1-prob)*d
    return {k: a[1]/sum(a) if sum(a) else .5 for k,a in averages.items()}


def witnesses(game, p, selection="all"):
    n = game["hands"]
    if selection not in ("all", "policy", "uniform", "best_response"):
        raise ValueError("invalid witness selection")
    if selection == "policy":
        return [p[:]]
    if selection == "uniform":
        return [[.5]*(4*n)]
    result = [p[:], [.5]*(4*n)] if selection == "all" else []
    br0 = p[:]
    q = values(game, br0)
    for i in range(n):
        br0[2*n+i] = float(q[2*n+i][1] > q[2*n+i][0])
    q = values(game, br0)
    for i in range(n):
        br0[i] = float(q[i][1] > q[i][0])
    br1 = p[:]
    q = values(game, br1)
    for k in list(range(n, 2*n)) + list(range(3*n, 4*n)):
        br1[k] = float(q[k][1] > q[k][0])
    return result + [br0, br1]


def abstract_gap(game, mapping, p):
    """Best responses restricted to the same card buckets."""
    n = game["hands"]
    def choose(policy, block, seat):
        q = values(game, policy)
        for bucket in set(mapping[seat]):
            members = [i for i, b in enumerate(mapping[seat]) if b == bucket]
            advantage = sum((q[block*n+i][1]-q[block*n+i][0])*q[block*n+i][2] for i in members)
            for i in members:
                policy[block*n+i] = float(advantage > 0)
    def root(policy):
        q = values(game, policy)
        return sum(((1-policy[i])*q[i][0]+policy[i]*q[i][1])*q[i][2] for i in range(n))
    br0, br1 = p[:], p[:]
    choose(br0, 2, 0)
    choose(br0, 0, 0)
    choose(br1, 1, 1)
    choose(br1, 3, 1)
    return max(0., root(br0)-root(br1))


def advantage_distance(a, b):
    """Infinity distance between binary action values centered on their mean."""
    return abs((a[1] - a[0]) - (b[1] - b[0])) / 2


def propose(game, mapping, policy, strategy, rng, witness_set="all", min_reach=1e-12):
    if strategy not in ("random", "witness", "advantage"):
        raise ValueError("unknown split strategy")
    n = game["hands"]
    candidates = []
    if witness_set not in ("all", "policy", "uniform", "best_response") or not math.isfinite(min_reach) or min_reach < 0:
        raise ValueError("invalid witness settings")
    signature = []
    if strategy in ("witness", "advantage"):
        signature = [values(game, w) for w in witnesses(game, policy, witness_set)]
    for seat in (0, 1):
        for bucket in sorted(set(mapping[seat])):
            members = [i for i, b in enumerate(mapping[seat]) if b == bucket]
            if len(members) < 2:
                continue
            for i in members:
                score = 0.
                for j in members:
                    if i == j:
                        continue
                    for witness in signature:
                        for block in (seat, seat+2):
                            a, b = witness[block*n+i], witness[block*n+j]
                            if a[2] and b[2]:
                                weight = 2*a[2]*b[2]/(a[2]+b[2])
                                if weight >= min_reach:
                                    distance = (advantage_distance(a, b) if strategy == "advantage"
                                                else max(abs(a[0]-b[0]), abs(a[1]-b[1])))
                                    score = max(score, weight * distance)
                candidates.append((score, seat, i))
    if not candidates:
        return None
    if strategy == "random":
        _, seat, card = rng.choice(candidates)
    elif strategy in ("witness", "advantage"):
        score, seat, card = max(candidates, key=lambda x: (x[0], -x[1], -x[2]))
        if score <= 1e-12:
            return None
    else:
        raise ValueError("unknown split strategy")
    new = [m[:] for m in mapping]
    new[seat][card] = max(new[seat])+1
    return new


def run(game, mode, rounds=200, seed=359, target=None, witness_set="all", min_reach=1e-12):
    if mode not in ("fixed", "witness", "advantage", "random", "uniform"):
        raise ValueError("invalid mode")
    if (type(rounds) is not int or rounds < 1 or type(seed) is not int or
            witness_set not in ("all", "policy", "uniform", "best_response") or
            not math.isfinite(min_reach) or min_reach < 0):
        raise ValueError("invalid refinement controls")
    if target is not None and (not math.isfinite(target) or target < 0):
        raise ValueError("invalid target")
    start = time.perf_counter()
    n = game["hands"]
    mapping = initial_mapping(game, n if mode == "uniform" else 2)
    # nosemgrep
    rng = random.Random(seed)  # nosec B311
    snapshots = []
    best = None
    # Two selective splits, then stop. Each candidate restarts regret state.
    for stage in range(3 if mode in ("witness", "advantage", "random") else 1):
        policy = solve(game, mapping, rounds)
        original = lift(game, mapping, policy)
        gap = float(exact_gap(game, original))
        row = {"stage": stage, "mapping": [m[:] for m in mapping], "original_nashconv_chips": gap,
               "abstract_nashconv_chips": abstract_gap(game, mapping, original),
               "bucket_count": sum(len(set(m)) for m in mapping),
               "lifted_policy": original,
               "policy_sha256": hashlib.sha256(json.dumps(original).encode()).hexdigest(),
               "seconds": time.perf_counter()-start}
        snapshots.append(row)
        if best is None or gap < snapshots[best]["original_nashconv_chips"]:
            best = stage
        if target is not None and gap <= target:
            break
        if mode in ("witness", "advantage", "random"):
            mapping = propose(game, mapping, original, mode, rng, witness_set, min_reach)
            if mapping is None:
                break
    return {"fixture_sha256": identity(game), "mode": mode, "rounds_per_candidate": rounds,
            "best_stage": best, "snapshots": snapshots, "seconds": time.perf_counter()-start}
