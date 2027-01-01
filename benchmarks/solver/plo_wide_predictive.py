"""Predictive regret matching for the bounded wide PLO river benchmark."""
import time

import numpy as np

from benchmarks.solver import plo_wide_time_to_quality as wide

METHODS = ("pcfr+", "hs-pcfr+-15", "hs-pcfr+-30", "pdcfr+")
HORIZON = 1000


def gamma_for(method, iteration, horizon=HORIZON):
    if method not in METHODS or iteration < 1 or horizon < 1:
        raise ValueError("invalid predictive schedule")
    if method == "pdcfr+":
        return 5.
    if method == "pcfr+":
        return 2.
    start = 15. if method == "hs-pcfr+-15" else 30.
    return start - 5. * min(iteration / horizon, 1.)


def predictive_policy(regret, loss_prediction, previous, discount=1.):
    """Match positive predictive regrets using the previous policy as baseline."""
    baseline = previous * loss_prediction[0] + (1. - previous) * loss_prediction[1]
    return wide.policy(discount * regret + baseline - loss_prediction)


def solve(j, m, method, checkpoints, horizon=HORIZON):
    if (method not in METHODS or horizon < 1 or not checkpoints or checkpoints[0] < 1
            or tuple(sorted(set(checkpoints))) != tuple(checkpoints)):
        raise ValueError("invalid predictive method or checkpoints")
    counter = [0]
    j, m = wide.CountingOperator(j, counter), wide.CountingOperator(m, counter)
    n = len(j)
    regrets = [np.zeros((2, n)) for _ in range(4)]
    predictions = [np.zeros((2, n)) for _ in range(4)]
    previous = [np.full(n, .5) for _ in range(4)]
    averages = [np.zeros((2, n)) for _ in range(4)]
    records, solve_seconds, verify_seconds, solve_products = [], 0., 0., 0
    for t in range(1, max(checkpoints) + 1):
        start = time.perf_counter()
        gamma = gamma_for(method, t, horizon)
        # Match the native CPU reference, including its zero discount at t=1.
        power = (t - 1) ** 2.3
        discount = power / (power + 1.) if method == "pdcfr+" else 1.
        prior = ((t - 1.) / t) ** gamma if method == "pdcfr+" else (t / (t + 1.)) ** gamma
        policies = [predictive_policy(r, p, prev, discount)
                    for r, p, prev in zip(regrets, predictions, previous)]
        x, y, z, w = policies
        for avg, p, reach in zip(averages, policies, (1., 1., x, 1.)):
            avg *= prior
            avg[0] += reach * p
            avg[1] += reach * (1. - p)
        qs = ((m @ y + z*(-5*(j @ (1-y))) + (1-z)*3*(m @ (1-y)),
               5*(j @ w) + 3*(m @ (1-w))),
              (-(m.T @ x), 5*(j.T @ (x*z)) - 3*(m.T @ (x*(1-z)))),
              (-5*(j @ (1-y)), 3*(m @ (1-y))),
              (-5*(j.T @ (1-x)), -3*(m.T @ (1-x))))
        for r, pred, (a, b), p in zip(regrets, predictions, qs, policies):
            value = p*a + (1.-p)*b
            delta = np.stack((a-value, b-value))
            r[:] = np.maximum(0., discount*r + delta)
            pred[:] = -delta
        previous = policies
        solve_seconds += time.perf_counter() - start
        solve_products = counter[0] - sum(r["verification_matvecs"] for r in records)
        if t in checkpoints:
            start = time.perf_counter()
            avg = [np.divide(a[0], a.sum(axis=0), out=np.full(n, .5),
                             where=a.sum(axis=0) > 0) for a in averages]
            before = counter[0]
            quality = wide.quality(j, m, avg)
            verification_matvecs = counter[0] - before
            verify_seconds += time.perf_counter() - start
            records.append({"iteration": t, "gamma": gamma, "solve_seconds": solve_seconds,
                            "verification_seconds": verify_seconds, "dense_matvecs": counter[0],
                            "verification_matvecs": verification_matvecs, **quality})
    hits = {}
    for target in wide.TARGETS:
        hit = next((r for r in records if r["exploitability_bb"] <= 10 * target), None)
        hits[str(target)] = ({k: hit[k] for k in ("iteration", "solve_seconds",
                                                   "verification_seconds")} if hit else None)
    return {"checkpoints": records, "targets_pot_fraction": hits, "stopping_reason": "fixed_horizon",
            "iterations": max(checkpoints), "precision": "float64", "infosets": 4*n,
            "terminal_evaluations_during_solve": 0, "terminal_matvecs_during_solve": solve_products,
            "storage_bytes": {"joint": j.nbytes, "showdown": m.nbytes,
                              "averages": sum(a.nbytes for a in averages),
                              "regrets": sum(r.nbytes for r in regrets),
                              "predictions": sum(p.nbytes for p in predictions),
                              "previous_policies": sum(p.nbytes for p in previous)}}
