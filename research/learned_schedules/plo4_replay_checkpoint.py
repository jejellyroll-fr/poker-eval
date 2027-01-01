"""Checkpoint and resume the bounded PLO4 solver on a frozen schedule."""
import hashlib
import json
import math

from .plo4_matched import MatchedRiver, MODES
from .plo4_transfer import MODEL_SHA256
from .provider import MODEL_SHA256 as DDCFR_SHA256, Replay


def digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def replay_for(game, result):
    mode = result["mode"]
    if mode not in MODES or not 10 <= len(result["schedule"]) <= 1000:
        raise ValueError("invalid schedule result")
    policy = DDCFR_SHA256 if mode == "learned_dcfr" else MODEL_SHA256 if mode == "learned" else "project-" + mode + "/v1"
    raw = json.dumps([game["game_hash"], mode, policy, result["schedule"]],
                     separators=(",", ":"), allow_nan=False)
    if hashlib.sha256(raw.encode()).hexdigest() != result["schedule_sha256"]:
        raise ValueError("schedule identity mismatch")
    # All entries contain alpha, beta and gamma, including predictive modes.
    replay = Replay("dcfr", result["schedule"],
                    policy_id=digest([game["game_hash"], mode, result["schedule_sha256"]]),
                    upstream_commit="matched-plo4-replay/v1")
    replay.game_hash, replay.mode = game["game_hash"], mode
    return replay


def advance(solver, replay, stop):
    if solver.river["game_hash"] != replay.game_hash or solver.mode != replay.mode:
        raise ValueError("solver and replay identity mismatch")
    bound = getattr(solver, "replay_identity", None)
    if bound is None and solver.iteration != 0:
        raise ValueError("unbound solver state")
    if bound is not None and bound != replay.identity:
        raise ValueError("solver and replay identity mismatch")
    if type(stop) is not int or not solver.iteration <= stop <= len(replay.entries):
        raise ValueError("invalid replay stop")
    solver.replay_identity = replay.identity
    while solver.iteration < stop:
        solver.step_schedule(replay.at(solver.iteration + 1))


def checkpoint(game, result, completed):
    replay = replay_for(game, result)
    solver = MatchedRiver(game, result["mode"])
    advance(solver, replay, completed)
    body = {"schema": "plo4-matched-replay-checkpoint/v1", "game": game["game_hash"],
            "mode": result["mode"], "cursor": replay.checkpoint(completed + 1),
            "state": {name: getattr(solver, name) for name in
                      ("regrets", "predictions", "previous", "averages")}}
    # Detach the snapshot from mutable solver arrays.
    body = json.loads(json.dumps(body, allow_nan=False))
    return {"body": body, "sha256": digest(body)}


def restore(game, result, document):
    replay = replay_for(game, result)
    body = document["body"]
    if (digest(body) != document["sha256"] or body.get("schema") != "plo4-matched-replay-checkpoint/v1"
            or body.get("game") != game["game_hash"] or body.get("mode") != result["mode"]):
        raise ValueError("checkpoint identity mismatch")
    next_iteration = replay.resume(body["cursor"])
    solver = MatchedRiver(game, result["mode"])
    state = body["state"]
    if set(state) != {"regrets", "predictions", "previous", "averages"}:
        raise ValueError("invalid checkpoint state")
    for name, rows in state.items():
        if (not isinstance(rows, list) or len(rows) != len(solver.keys) or
                any(not isinstance(row, list) or len(row) != len(key[1]) or
                    any(type(x) not in (int, float) or not math.isfinite(x) for x in row)
                    for row, key in zip(rows, solver.keys))):
            raise ValueError("invalid checkpoint shape or value")
        if name in ("previous", "averages") and any(x < 0 for row in rows for x in row):
            raise ValueError("invalid checkpoint probability mass")
        if name == "previous" and any(abs(sum(row)-1) > 1e-9 for row in rows):
            raise ValueError("invalid previous policy")
        if next_iteration == 1 and rows != getattr(solver, name):
            raise ValueError("noninitial state at initial cursor")
        setattr(solver, name, [row[:] for row in rows])
    solver.iteration = next_iteration - 1
    solver.replay_identity = replay.identity
    return solver, replay
