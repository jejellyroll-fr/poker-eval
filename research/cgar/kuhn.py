"""Counterexample-guided card abstraction on bounded Kuhn games (#359)."""
import argparse
import hashlib
import itertools
import json
import math
import random
import time
import tracemalloc

KEYS = tuple((p, c, h) for p, histories in ((0, ("", "pb")), (1, ("p", "b")))
             for c in range(3) for h in histories)
DEALS = tuple(itertools.permutations(range(3), 2))
ACTIONS = ("p", "b")

def identity(mapping):
    rows = [[*k, mapping[k]] for k in KEYS]
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()

def mapping_for(groups):
    # A card has the same bucket at all of a player's histories.
    if len(groups) != 2 or any(sorted(c for g in gs for c in g) != [0,1,2] or
                              any(not g for g in gs) for gs in groups):
        raise ValueError("each player's groups must partition the three cards")
    return {(p,c,h): min(g) for p,c,h in KEYS for g in groups[p] if c in g}

def validate(mapping):
    if set(mapping) != set(KEYS):
        raise ValueError("mapping must cover exactly the original information sets")
    for p in (0,1):
        for c in range(3):
            values = {mapping[k] for k in KEYS if k[:2] == (p,c)}
            if len(values) != 1 or any(type(x) is not int or x not in range(3) for x in values):
                raise ValueError("mapping must preserve the private card bucket across histories")
        for b in {mapping[k] for k in KEYS if k[0] == p}:
            members = [c for c in range(3) if card_bucket(mapping,p,c) == b]
            if not members or min(members) != b:
                raise ValueError("bucket IDs must be the lowest member card")

def bucket_key(k, mapping):
    return k[0], mapping[k], k[2]

def card_bucket(mapping, player, card):
    return mapping[next(k for k in KEYS if k[:2] == (player,card))]

def lift(abstract, mapping):
    validate(mapping)
    needed = {bucket_key(k,mapping) for k in KEYS}
    if set(abstract) != needed or any(
        len(row) != 2 or any(not math.isfinite(x) or x < 0 for x in row) or
        abs(sum(row)-1) > 1e-10 for row in abstract.values()):
        raise ValueError("incomplete or invalid abstract policy")
    return {k: abstract[bucket_key(k,mapping)][:] for k in KEYS}

def terminal(cards, hist, ante, bet):
    if hist == "bp": return ante
    if hist == "pbp": return -ante
    if hist in ("pp", "bb", "pbb"):
        stake = ante if hist == "pp" else ante+bet
        return stake if cards[0] > cards[1] else -stake
    return None

def value(policy, ante, bet):
    def walk(cards, hist):
        end = terminal(cards, hist, ante, bet)
        if end is not None: return end
        p = len(hist)%2
        q = policy[(p,cards[p],hist)]
        return sum(q[a]*walk(cards,hist+ACTIONS[a]) for a in range(2))
    result = sum(walk(c,"") for c in DEALS)/len(DEALS)
    del walk
    return result

def best_response(policy, player, ante, bet, mapping=None):
    keys = [k for k in KEYS if k[0] == player]
    buckets = sorted(set(bucket_key(k,mapping) if mapping else k for k in keys))
    best, witness = -float("inf"), None
    for choices in itertools.product((0,1), repeat=len(buckets)):
        choice = dict(zip(buckets, choices))
        candidate = dict(policy)
        for k in keys:
            a = choice[bucket_key(k,mapping) if mapping else k]
            candidate[k] = [1.-a, float(a)]
        v = (1 if player == 0 else -1)*value(candidate,ante,bet)
        if v > best:
            best, witness = v, candidate
    return best, witness

def certificate(policy, ante, bet, mapping=None):
    return max(0., sum(best_response(policy,p,ante,bet,mapping)[0] for p in (0,1)))

def actions_and_reach(policy, ante, bet):
    """Unnormalized counterfactual action values and opponent/chance reach."""
    values = {k: [0.,0.] for k in KEYS}
    mass = {k: 0. for k in KEYS}
    def walk(cards, hist, reach):
        end = terminal(cards,hist,ante,bet)
        if end is not None: return end
        p = len(hist)%2
        k = (p,cards[p],hist)
        children = []
        for a in range(2):
            r = reach[:]
            r[p] *= policy[k][a]
            children.append(walk(cards,hist+ACTIONS[a],r))
        w = reach[1-p]/len(DEALS)
        mass[k] += w
        for a in range(2):
            values[k][a] += (1 if p == 0 else -1)*w*children[a]
        return sum(policy[k][a]*children[a] for a in range(2))
    for cards in DEALS: walk(cards,"",[1.,1.])
    del walk
    return values, mass

def solve(mapping, ante, bet, rounds):
    validate(mapping)
    if type(rounds) is not int or rounds < 1 or not all(
            math.isfinite(x) and x > 0 for x in (ante,bet)) or not math.isfinite(ante+bet):
        raise ValueError("positive stakes and rounds required")
    buckets = sorted(set(bucket_key(k,mapping) for k in KEYS))
    regrets = {b: [0.,0.] for b in buckets}
    average = {b: [0.,0.] for b in buckets}
    for _ in range(rounds):
        probs = {}
        for b,r in regrets.items():
            pos = [max(0.,x) for x in r]
            probs[b] = [x/sum(pos) for x in pos] if sum(pos) else [0.5,0.5]
        policy = {k: probs[bucket_key(k,mapping)] for k in KEYS}
        q, _ = actions_and_reach(policy,ante,bet)
        # Aggregate original counterfactual values before updating each bucket.
        merged = {b: [0.,0.] for b in buckets}
        for k in KEYS:
            b = bucket_key(k,mapping)
            for a in range(2): merged[b][a] += q[k][a]
        for b in buckets:
            center = sum(probs[b][a]*merged[b][a] for a in range(2))
            for a in range(2):
                regrets[b][a] += merged[b][a]-center
        # Own reach is identical within a bucket in this perfect-recall game.
        for b in buckets:
            p, _, hist = b
            own = 1.
            for t, action in enumerate(hist):
                if t%2 == p:
                    prefix = (p, b[1], hist[:t])
                    own *= probs[prefix][ACTIONS.index(action)]
            for a in range(2): average[b][a] += own*probs[b][a]
    abstract = {b: ([x/sum(row) for x in row] if sum(row) else [0.5,0.5])
                for b,row in average.items()}
    return lift(abstract,mapping)

def signatures(policy, ante, bet):
    witnesses = [best_response(policy,p,ante,bet)[1] for p in (0,1)]
    witnesses.append({k: [0.5,0.5] for k in KEYS})
    result = {k: [] for k in KEYS}
    for q in witnesses:
        values, mass = actions_and_reach(q,ante,bet)
        for k in KEYS:
            result[k].append(([v/mass[k] for v in values[k]], mass[k]) if mass[k] > 0 else None)
    return result

def candidates(mapping, sig):
    validate(mapping)
    rows = []
    for p in (0,1):
        for a,b in itertools.combinations(range(3),2):
            if card_bucket(mapping,p,a) != card_bucket(mapping,p,b): continue
            score, witness = 0., None
            for k in KEYS:
                if k[:2] != (p,a): continue
                other = (p,b,k[2])
                for i,(x,y) in enumerate(zip(sig[k],sig[other])):
                    if x is None or y is None: continue
                    reach_weight = 2*x[1]*y[1]/(x[1]+y[1])
                    if reach_weight < 1e-12:
                        continue
                    d = reach_weight * max(abs(v-w) for v,w in zip(x[0],y[0]))
                    if d > score:
                        score, witness = d, {"history": k[2], "witness": i,
                                              "reach": [x[1],y[1]]}
            rows.append({"player":p,"cards":[a,b],"distance":score,"witness":witness})
    return sorted(rows, key=lambda x: (-x["distance"], x["player"], x["cards"]))

def split(mapping, player, card):
    validate(mapping)
    old = card_bucket(mapping,player,card)
    group = [c for c in range(3) if card_bucket(mapping,player,c) == old]
    if len(group) < 2: raise ValueError("cannot split a singleton")
    remain = min(c for c in group if c != card)
    out = dict(mapping)
    for k in KEYS:
        if k[0] == player and k[1] in group:
            out[k] = card if k[1] == card else remain
    validate(out)
    return out

def retain_best(snapshots):
    if not snapshots: raise ValueError("no certified snapshots")
    return min(snapshots, key=lambda x: x["original_nashconv"])

def run(ante, bet, rounds, mode, seed=359, max_buckets=6, target=None):
    if mode not in ("witness","random","uniform","fixed"): raise ValueError("invalid mode")
    if target is not None and (type(target) not in (int, float) or not math.isfinite(target) or target < 0):
        raise ValueError("invalid target")
    if type(max_buckets) is not int or not 4 <= max_buckets <= 6:
        raise ValueError("bucket budget must be between four and six")
    # nosemgrep
    rng = random.Random(seed)  # nosec B311
    groups = [[[0],[1],[2]]]*2 if mode == "uniform" else [[[0,1],[2]]]*2
    mapping = mapping_for(groups)
    snapshots, started = [], time.perf_counter()
    while True:
        t = time.perf_counter()
        policy = solve(mapping,ante,bet,rounds)
        solve_seconds = time.perf_counter()-t
        t = time.perf_counter()
        original = certificate(policy,ante,bet)
        internal = certificate(policy,ante,bet,mapping)
        certify_seconds = time.perf_counter()-t
        snapshot = {"schema": "cgar-kuhn-snapshot/v1",
                    "game_digest": hashlib.sha256(json.dumps(
                        ["kuhn-v1",ante,bet], separators=(",",":")).encode()).hexdigest(),
                    "mapping": [[*k,mapping[k]] for k in KEYS], "mapping_digest": identity(mapping),
                    "policy": [[*k,*policy[k]] for k in KEYS], "buckets": len(set(
                        (p,c) for (p,_,_),c in mapping.items())),
                    "original_nashconv": original, "abstract_nashconv": internal,
                    "solve_seconds": solve_seconds, "certify_seconds": certify_seconds,
                    "elapsed_seconds": time.perf_counter()-started}
        snapshot["information_sets"] = len(set(bucket_key(k,mapping) for k in KEYS))
        snapshot["additional_buckets"] = snapshot["buckets"] - 4
        snapshots.append(snapshot)
        if target is not None and original <= target:
            break
        if mode in ("witness", "random") and snapshot["buckets"] >= max_buckets:
            break
        if mode in ("fixed","uniform"): break
        t = time.perf_counter()
        if mode == "random":
            conflicts = [{"player": p, "cards": [a,b]} for p in (0,1)
                         for a,b in itertools.combinations(range(3),2)
                         if card_bucket(mapping,p,a) == card_bucket(mapping,p,b)]
        else:
            conflicts = candidates(mapping,signatures(policy,ante,bet))
        snapshot["witness_seconds"] = time.perf_counter()-t
        if not conflicts or (mode == "witness" and conflicts[0]["distance"] <= 0):
            break
        if mode == "random":
            choice = rng.choice(conflicts)
        else:
            choice = conflicts[0]
        snapshot["split"] = choice
        mapping = split(mapping,choice["player"],choice["cards"][0])
    best = retain_best(snapshots)
    return {"mode":mode,"ante":ante,"bet":bet,"seconds":time.perf_counter()-started,
            "best_digest":best["mapping_digest"],"snapshots":snapshots}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds",type=int,default=300)
    parser.add_argument("--memory",action="store_true")
    args = parser.parse_args()
    if args.rounds < 1: parser.error("positive rounds required")
    if args.memory: tracemalloc.start()
    cases = [run(1.,bet,args.rounds,mode) for bet in (1.,0.5,2.)
             for mode in ("fixed","random","witness","uniform")]
    peak = tracemalloc.get_traced_memory()[1] if args.memory else None
    print(json.dumps({"schema":"cgar-kuhn/v1","rounds":args.rounds,"seed":359,
                      "peak_traced_bytes":peak,"cases":cases},indent=2,allow_nan=False))

if __name__ == "__main__": main()
