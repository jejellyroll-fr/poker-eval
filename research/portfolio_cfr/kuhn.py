"""Experimental local Portfolio CFR on a bounded Kuhn game (#357).

All experts observe the same counterfactual utilities of the played profile.
The vanilla RM expert is the reference. No solver defaults are changed.
"""
import argparse
import hashlib
import itertools
import json
import math
import time
import tracemalloc

KEYS = tuple((p, card, hist) for p, histories in ((0, ("", "pb")), (1, ("p", "b")))
             for card in range(3) for hist in histories)
DEALS = tuple(itertools.permutations(range(3), 2))
MODES = ("rm", "rmplus", "portfolio")
PORTFOLIO_MODES = ("portfolio", "portfolio_hs15")

def dot(a, b):
    return sum(x*y for x, y in zip(a, b))

def regret_policy(regrets):
    pos = [max(0., x) for x in regrets]
    scale = max(pos)
    if not scale:
        return [0.5, 0.5]
    scaled = [x/scale for x in pos]
    return [x/sum(scaled) for x in scaled]

class Local:
    """One synchronous, unweighted local update with a fixed horizon."""
    def __init__(self, mode, horizon, bound):
        if mode not in MODES + ("portfolio_hs15",) or type(horizon) is not int or horizon < 1:
            raise ValueError("invalid mode or horizon")
        if not math.isfinite(bound) or bound <= 0:
            raise ValueError("invalid utility bound")
        self.mode, self.horizon, self.bound = mode, horizon, bound
        count = 3 if mode == "portfolio_hs15" else 2 if mode == "portfolio" else 1
        self.eta = math.sqrt(8 * math.log(max(2, count)) / horizon)
        self.regrets = [[0., 0.] for _ in range(count)]
        self.log_weights = [0.] * count if mode in PORTFOLIO_MODES else []
        self.rounds = 0

    def proposals(self):
        return [regret_policy(r) for r in self.regrets]

    def weights(self):
        if self.mode not in PORTFOLIO_MODES:
            return [1.]
        top = max(self.log_weights)
        w = [math.exp(x-top) for x in self.log_weights]
        return [x/sum(w) for x in w]

    def policy(self):
        experts, weights = self.proposals(), self.weights()
        return [sum(w*e[a] for w, e in zip(weights, experts)) for a in range(2)]

    def update(self, utility):
        if self.rounds >= self.horizon or len(utility) != 2 or any(
                not math.isfinite(x) for x in utility):
            raise ValueError("invalid update")
        if max(utility)-min(utility) > self.bound:
            raise ValueError("utility span exceeds declared bound")
        experts = self.proposals()
        rewards = [dot(p, utility) for p in experts]
        updated = []
        for k in range(len(experts)):
            row = []
            for a in range(2):
                previous = self.regrets[k][a]
                if self.mode == "portfolio_hs15" and k == 2:
                    # Discount the previous regret before adding this round's feedback.
                    t = self.rounds + 1
                    progress = min(1., t / self.horizon)
                    exponent = 1 + 3*progress if previous >= 0 else -1 - 2*progress
                    powered = t ** exponent
                    previous *= powered / (powered + 1)
                r = previous + (utility[a] - rewards[k])
                if not math.isfinite(r):
                    raise ValueError("regret overflow")
                plus = self.mode == "rmplus" or (self.mode in PORTFOLIO_MODES and k == 1)
                row.append(max(0., r) if plus else r)
            updated.append(row)
            # Subtract a common reward to keep the log weights well scaled.
            if self.mode in PORTFOLIO_MODES:
                self.log_weights[k] += self.eta * (rewards[k]-min(rewards)) / self.bound
        if self.log_weights:
            offset = max(self.log_weights)
            self.log_weights = [x-offset for x in self.log_weights]
        self.regrets = updated
        self.rounds += 1
        return rewards

    def state(self):
        return {"mode": self.mode, "horizon": self.horizon, "bound": self.bound,
                "regrets": self.regrets, "log_weights": self.log_weights,
                "rounds": self.rounds}

    @classmethod
    def restore(cls, state):
        obj = cls(state["mode"], state["horizon"], state["bound"])
        r, w, t = state["regrets"], state["log_weights"], state["rounds"]
        count = len(obj.regrets)
        if (len(r) != count or any(len(row) != 2 for row in r) or
            len(w) != (count if obj.mode in PORTFOLIO_MODES else 0) or
            type(t) is not int or not 0 <= t <= obj.horizon or
            any(not math.isfinite(x) for row in r for x in row) or
            any(not math.isfinite(x) for x in w) or
            (obj.mode == "rmplus" and min(r[0]) < 0) or
            (obj.mode in PORTFOLIO_MODES and min(r[1]) < 0)):
            raise ValueError("invalid local checkpoint")
        obj.regrets = [row[:] for row in r]
        obj.log_weights = w[:]
        obj.rounds = t
        return obj

def terminal(cards, hist, ante, bet):
    if hist == "bp":
        return ante
    if hist == "pbp":
        return -ante
    if hist in ("pp", "bb", "pbb"):
        stake = ante if hist == "pp" else ante+bet
        return stake if cards[0] > cards[1] else -stake
    return None

def traverse(policy, ante, bet):
    """Return unnormalized counterfactual action utilities and own reach."""
    utility = {k: [0., 0.] for k in KEYS}
    reach_sum = {k: 0. for k in KEYS}
    def walk(cards, hist, reach):
        end = terminal(cards, hist, ante, bet)
        if end is not None:
            return end
        p = len(hist) % 2
        key = (p, cards[p], hist)
        probs = policy[key]
        children = []
        for a, action in enumerate("pb"):
            next_reach = list(reach)
            next_reach[p] *= probs[a]
            children.append(walk(cards, hist+action, next_reach))
        # Chance probability is 1/6 and opponent reach excludes own reach.
        for a in range(2):
            utility[key][a] += (1 if p == 0 else -1) * reach[1-p] * children[a] / 6
        reach_sum[key] += reach[p] / 6
        return dot(probs, children)
    for cards in DEALS:
        walk(cards, "", [1., 1.])
    del walk  # Release the recursive closure before the next traversal.
    return utility, reach_sum

def expected(policy, ante, bet):
    def walk(cards, hist):
        end = terminal(cards, hist, ante, bet)
        if end is not None:
            return end
        p = len(hist) % 2
        probs = policy[(p, cards[p], hist)]
        return sum(probs[a] * walk(cards, hist+action) for a, action in enumerate("pb"))
    result = sum(walk(cards, "") for cards in DEALS) / 6
    del walk
    return result

def gap(policy, ante, bet):
    """Independent exhaustive pure best responses over each player's infosets."""
    best = []
    for p in (0, 1):
        keys = [k for k in KEYS if k[0] == p]
        values = []
        for bits in itertools.product((0, 1), repeat=len(keys)):
            candidate = dict(policy)
            candidate.update({k: [1.-b, float(b)] for k, b in zip(keys, bits)})
            values.append((1 if p == 0 else -1) * expected(candidate, ante, bet))
        best.append(max(values))
    return max(0., sum(best))

class Campaign:
    def __init__(self, mode, horizon, ante=1., bet=1.):
        if not all(math.isfinite(x) and x > 0 for x in (ante, bet)) or not math.isfinite(2*(ante+bet)):
            raise ValueError("positive finite stakes required")
        self.mode, self.horizon, self.ante, self.bet = mode, horizon, ante, bet
        # A conservative bound on the span of signed, unnormalized utilities.
        self.locals = {k: Local(mode, horizon, 2*(ante+bet)) for k in KEYS}
        self.average = {k: [0., 0.] for k in KEYS}
        self.rounds = 0

    def step(self):
        if self.rounds >= self.horizon:
            raise ValueError("horizon reached")
        policy = {k: self.locals[k].policy() for k in KEYS}
        utility, reach = traverse(policy, self.ante, self.bet)
        for k in KEYS:
            for a in range(2):
                self.average[k][a] += reach[k]*policy[k][a]
            self.locals[k].update(utility[k])
        self.rounds += 1

    def frozen(self):
        return {k: [x/sum(self.average[k]) for x in self.average[k]]
                if sum(self.average[k]) else [0.5, 0.5] for k in KEYS}

    def checkpoint(self):
        body = {"schema": "portfolio-kuhn/v1", "mode": self.mode, "horizon": self.horizon,
                "ante": self.ante, "bet": self.bet, "rounds": self.rounds,
                "locals": [self.locals[k].state() for k in KEYS],
                "average": [self.average[k] for k in KEYS]}
        # Serialize to detach all mutable state.
        raw = json.dumps(body, sort_keys=True, allow_nan=False)
        return {"body": json.loads(raw), "sha256": hashlib.sha256(raw.encode()).hexdigest()}

    @classmethod
    def restore(cls, checkpoint):
        b = checkpoint["body"]
        raw = json.dumps(b, sort_keys=True, allow_nan=False)
        if b["schema"] != "portfolio-kuhn/v1" or hashlib.sha256(raw.encode()).hexdigest() != checkpoint["sha256"]:
            raise ValueError("checkpoint identity mismatch")
        obj = cls(b["mode"], b["horizon"], b["ante"], b["bet"])
        if (len(b["locals"]) != len(KEYS) or len(b["average"]) != len(KEYS) or
            type(b["rounds"]) is not int or not 0 <= b["rounds"] <= obj.horizon):
            raise ValueError("invalid checkpoint shape")
        for k, local, avg in zip(KEYS, b["locals"], b["average"]):
            x = Local.restore(local)
            if (x.mode != obj.mode or x.horizon != obj.horizon or
                x.bound != 2*(obj.ante+obj.bet) or x.rounds != b["rounds"] or
                len(avg) != 2 or any(not math.isfinite(v) or v < 0 for v in avg)):
                raise ValueError("inconsistent checkpoint")
            obj.locals[k], obj.average[k] = x, avg[:]
        obj.rounds = b["rounds"]
        return obj

def run(mode, horizon, ante, bet, target, interval):
    if (type(interval) is not int or interval < 1 or type(target) not in (int, float) or
            not math.isfinite(target) or target <= 0):
        raise ValueError("positive finite target and positive integer interval required")
    c = Campaign(mode, horizon, ante, bet)
    start = time.perf_counter()
    checkpoints = []
    certification_seconds = 0.
    while c.rounds < horizon:
        c.step()
        if c.rounds % interval == 0 or c.rounds == horizon:
            tick = time.perf_counter()
            g = gap(c.frozen(), ante, bet)
            certification_seconds += time.perf_counter() - tick
            checkpoints.append({"round": c.rounds, "nashconv": g,
                                "seconds": time.perf_counter()-start})
            if g <= target:
                break
    return {"mode": mode, "ante": ante, "bet": bet, "target": target,
            "reached": checkpoints[-1]["nashconv"] <= target,
            "checkpoints": checkpoints, "seconds": time.perf_counter()-start,
            "certification_seconds": certification_seconds}

def equal_time(mode, horizon, ante, bet, seconds):
    """Fixed solve-time budget; score the final policy outside that budget."""
    if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("positive finite time budget required")
    c = Campaign(mode, horizon, ante, bet)
    start = time.perf_counter()
    while c.rounds < horizon and time.perf_counter() - start < seconds:
        c.step()
    elapsed = time.perf_counter() - start
    return {"rounds": c.rounds, "solve_seconds": elapsed,
            "nashconv": gap(c.frozen(), ante, bet)}

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--rounds", type=int, default=3000)
    p.add_argument("--interval", type=int, default=100)
    p.add_argument("--target", type=float, default=0.02)
    p.add_argument("--memory", action="store_true")
    args = p.parse_args()
    if args.rounds < 1 or args.interval < 1 or not math.isfinite(args.target) or args.target <= 0:
        p.error("positive finite settings required")
    if args.memory:
        tracemalloc.start()
    results = [run(mode, args.rounds, 1., bet, args.target, args.interval)
               for bet in (1., 0.5, 2.) for mode in MODES]
    peak = tracemalloc.get_traced_memory()[1] if args.memory else None
    print(json.dumps({"schema": "portfolio-kuhn-benchmark/v1", "rounds": args.rounds,
                      "interval": args.interval, "tracemalloc_peak_bytes": peak,
                      "results": results}, indent=2, allow_nan=False))

if __name__ == "__main__":
    main()
