"""Resumable F64 state for the bounded sequence-form reference solvers."""

import hashlib
import json
import math
import os
import tempfile

import numpy as np

SCHEMA = "pe-sequence-first-order-checkpoint/v1"


def identity(algorithm, arrays, tolerance, source):
    digest = hashlib.sha256()
    digest.update(json.dumps([SCHEMA, algorithm, tolerance, source], allow_nan=False).encode())
    for array in arrays:
        value = np.asarray(array, dtype="<f8", order="C")
        digest.update(json.dumps(list(value.shape)).encode())
        digest.update(value.tobytes())
    return digest.hexdigest()


def initialize(algorithm, payoff, flow0, rhs0, flow1, rhs1, uniform0, uniform1,
               project, tolerance, source, resume=False):
    if not np.all(np.isfinite(payoff)) or not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError("finite payoff and positive projection tolerance required")
    key = identity(algorithm, (payoff, flow0.toarray(), rhs0, flow1.toarray(), rhs1),
                   tolerance, source)
    if algorithm == "mirror_prox":
        norm = float(np.linalg.norm(payoff, ord="fro"))
        return {"algorithm": algorithm, "identity": key, "iteration": 0,
                "norm": norm, "x": uniform0.copy(), "y": uniform1.copy(),
                "sum_x": np.zeros_like(uniform0), "sum_y": np.zeros_like(uniform1)}
    if algorithm != "egt":
        raise ValueError("unknown first-order algorithm")
    norm = float(np.linalg.norm(payoff, ord=2))
    if resume:
        # The loader needs shapes and identity only. Avoid discarded projections.
        return {"algorithm": algorithm, "identity": key, "iteration": 0, "norm": norm,
                "x": uniform0.copy(), "y": uniform1.copy(), "mu_x": norm, "mu_y": norm}
    x0 = project(np.zeros_like(uniform0), flow0, rhs0, uniform0, tolerance)
    y0 = project(np.zeros_like(uniform1), flow1, rhs1, uniform1, tolerance)
    if norm:
        y = project(-(payoff.T @ x0) / norm, flow1, rhs1, y0, tolerance)
        x = project(x0 + (payoff @ y) / norm, flow0, rhs0, x0, tolerance)
    else:
        x, y = x0, y0
    return {"algorithm": algorithm, "identity": key, "iteration": 0, "norm": norm,
            "x": x, "y": y, "mu_x": norm, "mu_y": norm}


def advance(state, payoff, flow0, rhs0, flow1, rhs1, project, tolerance):
    x, y = state["x"], state["y"]
    if state["algorithm"] == "mirror_prox":
        step = 0.5 / state["norm"] if state["norm"] else 1.0
        mid_x = project(x + step * (payoff @ y), flow0, rhs0, x, tolerance)
        mid_y = project(y - step * (payoff.T @ x), flow1, rhs1, y, tolerance)
        next_x = project(x + step * (payoff @ mid_y), flow0, rhs0, mid_x, tolerance)
        next_y = project(y - step * (payoff.T @ mid_x), flow1, rhs1, mid_y, tolerance)
        state["sum_x"] += mid_x
        state["sum_y"] += mid_y
        state["x"], state["y"] = next_x, next_y
    elif state["algorithm"] == "egt":
        norm = state["norm"]
        if norm:
            tau = 2.0 / (state["iteration"] + 3.0)
            mx, my = state["mu_x"], state["mu_y"]
            if state["iteration"] % 2 == 0:
                dot = project((payoff @ y) / mx, flow0, rhs0, x, tolerance)
                hat = (1 - tau) * x + tau * dot
                other = project(-(payoff.T @ hat) / my, flow1, rhs1, y, tolerance)
                tilde = project(dot + tau / ((1 - tau) * mx) * (payoff @ other),
                                flow0, rhs0, dot, tolerance)
                state["y"] = (1 - tau) * y + tau * other
                state["x"] = (1 - tau) * x + tau * tilde
                state["mu_x"] *= 1 - tau
            else:
                dot = project(-(payoff.T @ x) / my, flow1, rhs1, y, tolerance)
                hat = (1 - tau) * y + tau * dot
                other = project((payoff @ hat) / mx, flow0, rhs0, x, tolerance)
                tilde = project(dot - tau / ((1 - tau) * my) * (payoff.T @ other),
                                flow1, rhs1, dot, tolerance)
                state["x"] = (1 - tau) * x + tau * other
                state["y"] = (1 - tau) * y + tau * tilde
                state["mu_y"] *= 1 - tau
    else:
        raise ValueError("unknown first-order algorithm")
    state["iteration"] += 1
    if not all(np.all(np.isfinite(v)) for v in state.values() if isinstance(v, np.ndarray)):
        raise ValueError("nonfinite first-order state")


def solution(state):
    if not state["iteration"]:
        raise ValueError("at least one iteration is required")
    if state["algorithm"] == "mirror_prox":
        return state["sum_x"] / state["iteration"], state["sum_y"] / state["iteration"]
    return state["x"], state["y"]


def save(path, state):
    path = os.path.abspath(path)
    payload = {"schema": SCHEMA, **{k: v.tolist() if isinstance(v, np.ndarray) else v
                                    for k, v in state.items()}}
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".first-order-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, sort_keys=True, allow_nan=False)
            stream.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def load(path, initial, flow0, rhs0, flow1, rhs1):
    with open(path, encoding="utf-8") as stream:
        raw = json.load(stream)
    if raw.pop("schema", None) != SCHEMA or set(raw) != set(initial):
        raise ValueError("incompatible checkpoint schema")
    if any(raw[k] != initial[k] for k in ("algorithm", "identity", "norm")):
        raise ValueError("checkpoint belongs to a different game or configuration")
    if type(raw["iteration"]) is not int or raw["iteration"] < 0:
        raise ValueError("invalid checkpoint iteration")
    if raw["algorithm"] == "egt":
        n = raw["iteration"]
        expected = (initial["norm"] / (2 * ((n + 1) // 2) + 1),
                    initial["norm"] / (n // 2 + 1))
        if any(not isinstance(raw[k], (int, float)) or
               not math.isclose(raw[k], v, rel_tol=1e-12, abs_tol=0.0)
               for k, v in zip(("mu_x", "mu_y"), expected)):
            raise ValueError("invalid smoothing schedule")
    for key, value in initial.items():
        if isinstance(value, np.ndarray):
            raw[key] = np.asarray(raw[key], dtype=np.float64)
            if raw[key].shape != value.shape or not np.all(np.isfinite(raw[key])):
                raise ValueError("invalid checkpoint array")
        elif key in ("mu_x", "mu_y") and not (0 <= raw[key] <= initial["norm"]):
            raise ValueError("invalid smoothing parameter")
    for key, flow, rhs in (("x", flow0, rhs0), ("y", flow1, rhs1)):
        if np.min(raw[key]) < -1e-8 or np.max(np.abs(flow @ raw[key] - rhs)) > 1e-7:
            raise ValueError("infeasible checkpoint realization plan")
    if raw["algorithm"] == "mirror_prox":
        for key, flow, rhs in (("sum_x", flow0, rhs0), ("sum_y", flow1, rhs1)):
            count = raw["iteration"]
            if count == 0:
                if np.any(raw[key] != 0):
                    raise ValueError("invalid empty checkpoint average")
                continue
            average = raw[key] / count
            if np.min(average) < -1e-8 or np.max(np.abs(flow @ average - rhs)) > 1e-7 + 1e-12:
                raise ValueError("infeasible checkpoint average")
    return raw
