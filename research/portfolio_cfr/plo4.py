"""Bounded weighted PLO4 river portfolio using shared counterfactual feedback."""
import hashlib
import json
from pathlib import Path
import math
import time

from research.cd_cfr.plo_river_campaign import fixture, traversal, exact_gap
from .kuhn import Local, MODES

ROOT = Path(__file__).resolve().parents[2]
SPOTS = ROOT / "benchmarks/baseline/pe_plo4_time_to_target_spots.json"
NAMES = ("k9_certified", "a7_dry", "qj_wet")


def load_game(name, hands=4):
    if name not in NAMES or not 2 <= hands <= 16:
        raise ValueError("unsupported bounded fixture")
    spots = json.loads(SPOTS.read_text())["spots"]
    spot = next(s for s in spots if s["id"] == name)
    return fixture(spot, hands=hands)


def identity(game):
    raw = json.dumps(game["identity"], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


class Campaign:
    def __init__(self, game, mode, horizon):
        if mode not in MODES + ("portfolio_hs15",) or type(horizon) is not int or horizon < 1:
            raise ValueError("invalid mode or horizon")
        self.game, self.mode, self.horizon = game, mode, horizon
        self.n = game["hands"]
        self.bound = 2 * float(game["half"] + game["bet"])
        self.locals = [Local(mode, horizon, self.bound) for _ in range(4*self.n)]
        self.average = [[0., 0.] for _ in self.locals]
        self.rounds = 0

    def step(self):
        if self.rounds >= self.horizon:
            raise ValueError("horizon reached")
        policies = [local.policy() for local in self.locals]
        probabilities = [p[1] for p in policies]
        delta = traversal(self.game, probabilities)
        for k, (local, policy) in enumerate(zip(self.locals, policies)):
            own = 1-probabilities[k-2*self.n] if 2*self.n <= k < 3*self.n else 1.
            for a in range(2):
                self.average[k][a] += own*policy[a]
            # The traversal supplies the difference between action 1 and 0.
            # Both experts and Hedge are invariant to a common utility offset.
            local.update([0., delta[k]])
        self.rounds += 1

    def frozen(self):
        return [r[1]/sum(r) if sum(r) else .5 for r in self.average]

    def gap(self):
        return float(exact_gap(self.game, self.frozen()))

    def checkpoint(self):
        body = {"schema": "portfolio-plo4/v1", "game": identity(self.game), "mode": self.mode,
                "horizon": self.horizon, "rounds": self.rounds,
                "locals": [x.state() for x in self.locals], "average": self.average}
        raw = json.dumps(body, sort_keys=True, allow_nan=False)
        return {"body": json.loads(raw), "sha256": hashlib.sha256(raw.encode()).hexdigest()}

    @classmethod
    def restore(cls, game, document):
        body = document["body"]
        raw = json.dumps(body, sort_keys=True, allow_nan=False)
        if body["schema"] != "portfolio-plo4/v1" or body["game"] != identity(game) or \
                hashlib.sha256(raw.encode()).hexdigest() != document["sha256"]:
            raise ValueError("checkpoint identity mismatch")
        obj = cls(game, body["mode"], body["horizon"])
        rounds = body["rounds"]
        if type(rounds) is not int or not 0 <= rounds <= obj.horizon or \
                len(body["locals"]) != len(obj.locals) or len(body["average"]) != len(obj.locals):
            raise ValueError("invalid checkpoint shape")
        for i, (state, avg) in enumerate(zip(body["locals"], body["average"])):
            local = Local.restore(state)
            if local.mode != obj.mode or local.horizon != obj.horizon or local.bound != obj.bound or \
                    local.rounds != rounds or len(avg) != 2 or any(not math.isfinite(x) or x < 0 for x in avg):
                raise ValueError("inconsistent checkpoint")
            obj.locals[i], obj.average[i] = local, avg[:]
        obj.rounds = rounds
        return obj


def run(game, mode, horizon=1000, interval=50, target=None):
    if interval < 1:
        raise ValueError("invalid interval")
    target = float(game["half"]*2)*.01 if target is None else target
    if not math.isfinite(target) or target <= 0:
        raise ValueError("invalid target")
    campaign = Campaign(game, mode, horizon)
    start, cert = time.perf_counter(), 0.
    checkpoints = []
    while campaign.rounds < horizon:
        campaign.step()
        if campaign.rounds % interval == 0 or campaign.rounds == horizon:
            tick = time.perf_counter()
            gap = campaign.gap()
            cert += time.perf_counter()-tick
            checkpoints.append({"round": campaign.rounds, "nashconv_chips": gap})
            if gap <= target:
                break
    return {"mode": mode, "target_chips": target, "reached": checkpoints[-1]["nashconv_chips"] <= target,
            "seconds": time.perf_counter()-start, "certification_seconds": cert, "checkpoints": checkpoints}


def equal_time(game, mode, seconds=.05, horizon=10000):
    c = Campaign(game, mode, horizon)
    start = time.perf_counter()
    last_policy, completed, elapsed = c.frozen(), 0, 0.
    while c.rounds < horizon and time.perf_counter()-start < seconds:
        c.step()
        now = time.perf_counter()-start
        if now > seconds:
            break
        last_policy, completed, elapsed = c.frozen(), c.rounds, now
    return {"rounds": completed, "solve_seconds": elapsed,
            "nashconv_chips": float(exact_gap(game, last_policy))}
