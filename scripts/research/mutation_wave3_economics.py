"""Business mutation probes. Mutants run in fresh interpreters; only assertions kill.

Run from the repository root:
    python scripts/research/mutation_wave3_economics.py --run research/strategy_generalization <output-directory>
The script never modifies production source. Source replacements are checked
for uniqueness and executed in memory in the child process.
"""
import hashlib
import json
import subprocess
import sys
import types
from pathlib import Path

S = "safety_constrained_economics"
E = "economic_sensitivity_pareto"
B = "economic_break_even"
M = "mixed_minimax_regret"


def rejects(call):
    try:
        call()
    except (ValueError, TypeError):
        return True
    return False


def safety(s=None, matrix=None):
    from safety_constrained_economics import optimize
    if matrix is None:
        matrix = {"candidate_ev_by_model_chips": {
            "a": {"m": 0.0}, "b": {"m": 10.0}},
            "intervention_count": {"a": 0, "b": 2},
            "coverage": {"a": 1.0, "b": 0.0}}
    return optimize(matrix, nominal_prior={"m": 1.0}, reference_candidate="a",
                    safety={} if s is None else s)


def threshold(a, b, c, d):
    from economic_break_even import pairwise_threshold
    return pairwise_threshold(a, b, c, d)


class Blob:
    def __init__(self, value):
        self.data = json.dumps(value, sort_keys=True).encode()
    def read_bytes(self):
        return self.data
    def resolve(self):
        # The probe uses in-memory contents and a synthetic display path.
        return Path("synthetic-input.json").resolve()


def sensitivity(*, collision=None, tamper=None, suboptimal=False, prior_collision=False):
    from economic_sensitivity_pareto import analyze_sensitivity
    from mixed_minimax_regret import solve_mixed_minimax_regret
    values = {"certified_transfer": {"s": 2, "p": 0},
              "target_category_argmax": {"s": 0, "p": 2}}
    if collision:
        values[collision] = {"s": 1, "p": 1}
    source = Blob({"schema": "pe-finite-opponent-robustness/v1",
                   "candidate_ev_by_model_chips": values})
    mini = solve_mixed_minimax_regret(values)
    mini["schema"] = "pe-mixed-minimax-regret/v1"
    mini["source_artifact"] = {"sha256": hashlib.sha256(source.data).hexdigest()}
    if tamper == "hash":
        mini["source_artifact"]["sha256"] = "0" * 64
    if tamper == "model":
        mini["opponent_model_ids"][0] = "unknown"
    if tamper == "cell":
        mini["candidate_ev_by_model_chips"]["certified_transfer"]["s"] = 9
    if suboptimal:
        mini["candidate_weights"] = {"certified_transfer": 1, "target_category_argmax": 0}
        mini["expected_regret_by_model_chips"] = {"s": 0, "p": 2}
        mini["worst_case_expected_regret_chips"] = 2
    priors = {"nominal": {"s": 0.75, "p": 0.25}}
    if prior_collision:
        priors["solver_passive_p_0.5"] = {"s": 0.5, "p": 0.5}
    scenario = Blob({"schema": "pe-economic-sensitivity-scenarios/v1",
                     "opponent_priors": priors, "two_model_passive_weights": [0.5],
                     "solver_model_id": "s", "passive_model_id": "p",
                     "break_even_reference": {"passive_weight": 0.5, "report_sha256": "0"*64}})
    return analyze_sensitivity(source, Blob(mini), scenario)


def probe(n):
    from economic_sensitivity_pareto import _mixture_vector, _prior
    from mixed_minimax_regret import solve_mixed_minimax_regret
    from safety_constrained_economics import _distribution, _finite, _json_loads
    if n == 1:
        assert rejects(lambda: safety({"max_intervention": 0}))
    elif n == 2:
        assert rejects(lambda: _json_loads('{"x":1,"x":2}'))
    elif n == 3:
        assert rejects(lambda: _finite(True, "cost"))
    elif n == 4:
        assert rejects(lambda: _finite(float("nan"), "EV"))
    elif n == 5:
        assert rejects(lambda: _finite(float("inf"), "weight"))
    elif n == 6:
        from safety_constrained_economics import optimize
        assert rejects(lambda: optimize({"candidate_ev_by_model_chips": {"a": {"m": 1}}},
                                        nominal_prior={"m": 1}, reference_candidate="missing", safety={}))
    elif n == 7:
        r = safety({"max_interventions": 0},
                   {"candidate_ev_by_model_chips": {"a": {"m": 0}, "b": {"m": 10}},
                    "intervention_count": {"a": 0}})
        assert r["candidate_weights"]["b"] == 0
    elif n == 8:
        assert rejects(lambda: safety({"minimum_coverage": 1},
                       {"candidate_ev_by_model_chips": {"a": {"m": 0}, "b": {"m": 10}},
                        "coverage": {"a": 1}}))
    elif n == 9:
        assert abs(safety({"max_regret_chips": 3})["expected_ev_chips"] - 10) < 1e-8
        from safety_constrained_economics import optimize
        r = optimize({"candidate_ev_by_model_chips": {"a": {"m": 10, "n": 0}, "b": {"m": 0, "n": 10}}},
                     nominal_prior={"m": 1, "n": 0}, reference_candidate="a",
                     safety={"max_regret_chips": 5})
        assert abs(r["expected_ev_chips"] - 5) < 1e-8
    elif n == 10:
        assert safety({"minimum_ev_by_model_chips": {"m": 8}})["status"] == "FEASIBLE"
        assert safety({"minimum_ev_by_model_chips": {"m": 11}})["status"] == "INFEASIBLE"
    elif n == 11:
        assert rejects(lambda: safety({}, {"candidate_ev_by_model_chips": {
            "a": {"m": 0}, "global_safety_optimum": {"m": 10}}}))
    elif n == 12:
        assert rejects(lambda: sensitivity(collision="historical_mixed_minimax_regret"))
    elif n == 13:
        r = sensitivity()
        assert r["best_mixtures_and_regret_by_prior"]["nominal"]["best_ev_chips"] == 1.5
        assert r["best_mixtures_and_regret_by_prior"]["nominal"]["best_mixtures"]
    elif n == 14:
        r = sensitivity()
        regrets = r["best_mixtures_and_regret_by_prior"]["solver_passive_p_0.5"]["regret_from_best_by_mixture_chips"]
        assert all(v >= 0 for v in regrets.values())
        r = r["best_mixtures_and_regret_by_prior"]["nominal"]
        assert all(v >= 0 for v in r["regret_from_best_by_mixture_chips"].values())
    elif n == 15:
        r = solve_mixed_minimax_regret({"a": {"s": 10, "p": 0}, "b": {"s": 0, "p": 10}})
        assert abs(r["worst_case_expected_regret_chips"] - 5) < 1e-8
    elif n == 16:
        r = _mixture_vector({"a": 0.4, "b": 0.6000000000001},
                            {"a": {"m": 1e15}, "b": {"m": 1e15}}, ["m"])
        assert r["m"] == 10**15
    elif n == 17:
        assert threshold(1, 2, 0, 0)["crossing_status"] == "OUTSIDE_PROBABILITY_DOMAIN"
    elif n == 18:
        assert threshold(0, 1, 2, 2)["crossing_status"] == "OUTSIDE_PROBABILITY_DOMAIN"
    elif n == 19:
        assert threshold(0, 1, 0, 0)["feasible_probability_crossing"] == 0
    elif n == 20:
        assert threshold(1, 0, 0, 0)["feasible_probability_crossing"] == 1
    elif n == 21:
        assert threshold(0, 2, 2, 3)["feasible_probability_crossing"] is None
    elif n == 22:
        assert threshold(1, 2, 0, 1)["crossing_status"] == "PARALLEL"
    elif n == 23:
        assert threshold(1, 2, 1, 2)["status"] == "EQUIVALENT"
    elif n == 24:
        assert rejects(lambda: _prior({"m": 0.2}, ["m"], "prior"))
    elif n == 25:
        assert rejects(lambda: _distribution({"m": 0.2}, ["m"], "prior"))
    elif n == 26:
        assert rejects(lambda: sensitivity(tamper="cell"))
    elif n == 27:
        assert rejects(lambda: sensitivity(tamper="model"))
    elif n == 28:
        assert rejects(lambda: sensitivity(tamper="hash"))
    elif n == 29:
        assert rejects(lambda: sensitivity(suboptimal=True))
    elif n == 30:
        assert safety({"minimum_ev_by_model_chips": {"m": 11}})["status"] == "INFEASIBLE"
    elif n == 31:
        r = safety({"minimum_coverage": 1})
        assert r["status"] == "FEASIBLE" and abs(r["expected_ev_chips"]) < 1e-8
    elif n == 32:
        from safety_constrained_economics import optimize
        r = optimize({"candidate_ev_by_model_chips": {"a": {"m": 0, "n": 10}, "b": {"m": 10, "n": 0}}}, nominal_prior={"m": 0, "n": 1}, reference_candidate="a", safety={"max_downside_vs_reference_by_model_chips": {"n": 2}})
        assert r["status"] == "FEASIBLE" and r["expected_ev_chips"] == 10
    elif n == 33:
        r = safety({"max_interventions": 1})
        assert r["status"] == "FEASIBLE" and abs(r["expected_ev_chips"] - 5) < 1e-8
    elif n == 34:
        r = solve_mixed_minimax_regret({"a": {"s": 8, "p": 0}, "b": {"s": 0, "p": 8}})
        assert r["per_model_best_candidate_ev_chips"] == {"s": 8, "p": 8}
    elif n == 35:
        assert rejects(lambda: sensitivity(prior_collision=True))
    elif n == 36:
        r = threshold(0, 4, 2, 1)
        assert r["feasible_probability_crossing"] is not None and abs(r["feasible_probability_crossing"] - 0.4) < 1e-10
    else:
        raise ValueError(n)


# Each tuple is module, exact unique source fragment, replacement, description.
MUTATIONS = [
(S, 'if unknown:', 'if False and unknown:', 'ignore unknown safety keys'),
(S, 'if key in result:', 'if False and key in result:', 'accept duplicate JSON keys'),
(S, 'if isinstance(value, bool) or not isinstance(value, (int, float)):', 'if not isinstance(value, (int, float)):', 'accept boolean as number'),
(S, 'if not math.isfinite(result):', 'if math.isinf(result):', 'accept NaN'),
(S, 'if not math.isfinite(result):', 'if math.isnan(result):', 'accept infinity'),
(S, 'if reference_candidate not in candidates:\n        raise ValueError("reference candidate is absent")', 'if reference_candidate not in candidates:\n        reference_candidate = candidates[0]', 'silently replace absent reference'),
(S, 'if unknown_complexity and any(key in safety for key in ("max_complexity", "max_interventions")):', 'if False and unknown_complexity and any(key in safety for key in ("max_complexity", "max_interventions")):', 'permit unknown costs under cap'),
(S, 'if candidate not in coverage_map:\n        return None', 'if candidate not in coverage_map:\n        return 1.0', 'assume unknown coverage complete'),
(S, 'if "max_regret_chips" in safety:', 'if False and "max_regret_chips" in safety:', 'ignore regret cap'),
(S, 'constraints.append((f"minimum_ev/{model}", {c: -values[c][model] for c in candidates}, -floor))', 'constraints.append((f"minimum_ev/{model}", {c: values[c][model] for c in candidates}, -floor))', 'reverse minimum EV inequality'),
(S, 'if collisions:', 'if False and collisions:', 'overwrite safety frontier identity'),
(E, 'if collisions:', 'if False and collisions:', 'overwrite pure minimax identity'),
(E, 'best = max(exact_scores.values())', 'best = min(exact_scores.values())', 'rank the worst policy as best'),
(E, 'name: chip_value(best - value) for name, value in exact_scores.items()', 'name: chip_value(value - best) for name, value in exact_scores.items()', 'reverse regret sign'),
(M, 'Fraction(oracle[model]) - Fraction(values[candidate][model])', 'Fraction(values[candidate][model]) - Fraction(oracle[model])', 'reverse minimax regret'),
(E, 'for candidate, weight in weights.items()) / total', 'for candidate, weight in weights.items())', 'omit mixture normalization'),
(B, 'if root < 0 or root > 1:', 'if root > 1:', 'accept negative probability'),
(B, 'if root < 0 or root > 1:', 'if root < 0:', 'accept probability above one'),
(B, 'if root < 0 or root > 1:', 'if root <= 0 or root > 1:', 'reject zero endpoint'),
(B, 'if root < 0 or root > 1:', 'if root < 0 or root >= 1:', 'reject one endpoint'),
(B, '"feasible_probability_crossing": feasible,', '"feasible_probability_crossing": feasible if feasible is not None else (1.0 if location == "OUTSIDE_PROBABILITY_DOMAIN" else None),', 'fabricate endpoint for out-of-domain root'),
(B, 'location = "IDENTICAL" if x0 == 0 else "PARALLEL"', 'location = "PARALLEL" if x0 == 0 else "IDENTICAL"', 'confuse parallel and identical'),
(B, 'status = "EQUIVALENT" if x0 == 0 else (', 'status = "ALWAYS_A_BETTER" if x0 == 0 else (', 'deny indifference'),
(E, 'or not math.isclose(sum(result.values()), 1.0, abs_tol=1e-12, rel_tol=0.0)', 'or False', 'accept invalid prior normalization'),
(S, 'or not math.isclose(sum(result.values()), 1.0, abs_tol=1e-12)', 'or False', 'accept invalid distribution'),
(E, 'if not math.isclose(_finite(reported_matrix[candidate][model], "minimax matrix EV"),', 'if False and not math.isclose(_finite(reported_matrix[candidate][model], "minimax matrix EV"),', 'ignore changed EV matrix cell'),
(E, 'or set(mini.get("opponent_model_ids", [])) != set(model_ids)):', 'or False):', 'ignore mismatched model identity'),
(E, 'or mini.get("source_artifact", {}).get("sha256") != hashlib.sha256(matrix_bytes).hexdigest()):', 'or False):', 'ignore source provenance mismatch'),
(E, 'if not math.isclose(max(actual_regrets.values()), optimum, rel_tol=1e-10, abs_tol=1e-9):', 'if False and not math.isclose(max(actual_regrets.values()), optimum, rel_tol=1e-10, abs_tol=1e-9):', 'accept suboptimal minimax mixture'),
(S, '"status": "INFEASIBLE",', '"status": "FEASIBLE",', 'claim feasibility for empty region'),
(S, 'constraints.append(("minimum_coverage", {c: -coverage_by_candidate[c]', 'constraints.append(("minimum_coverage", {c: coverage_by_candidate[c]', 'reverse coverage coefficient'),
(S, 'floor = values[reference_candidate][model] - amount', 'floor = values[reference_candidate][model] + amount', 'reverse downside allowance'),
(S, 'constraints.append((cap_key, {c: complexity.get(c, 0.0) for c in candidates}, cap))', 'constraints.append((cap_key, {c: complexity.get(c, 0.0) for c in candidates}, -cap))', 'reverse complexity budget'),
(M, 'oracle = {model: max(values[candidate][model] for candidate in candidates)', 'oracle = {model: min(values[candidate][model] for candidate in candidates)', 'use worst instead of best reference'),
(E, 'if prior_name in declared_priors:', 'if False and prior_name in declared_priors:', 'silently rename colliding declared prior'),
(B, 'root = x0 / (x0 - x1)', 'root = x1 / (x0 - x1)', 'compute incorrect crossing ratio'),
]


def child(module_dir, number):
    sys.path.insert(0, str(module_dir))
    module, old, new, _description = MUTATIONS[number - 1]
    path = module_dir / (module + ".py")
    source = path.read_text()
    if source.count(old) != 1:
        raise RuntimeError(f"M{number:02}: anchor count {source.count(old)}")
    modified = source.replace(old, new, 1)
    target = types.ModuleType(module)
    target.__file__ = str(path)
    sys.modules[module] = target
    exec(compile(modified, str(path), "exec"), target.__dict__)  # noqa: S102 - deliberate in-memory mutation
    probe(number)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Mutation probes require assertions enabled")
    if len(sys.argv) > 1 and sys.argv[1] == "--child":
        try:
            child(Path(sys.argv[2]), int(sys.argv[3]))
        except AssertionError:
            print("BUSINESS_ASSERTION_FAILED")
            sys.exit(10)
        except Exception as error:  # noqa: BLE001 - record non-business errors separately
            print(f"ERROR {type(error).__name__}: {error}")
            sys.exit(20)
        print("SURVIVED")
        sys.exit(0)
    if len(sys.argv) != 4 or sys.argv[1] != "--run":
        raise SystemExit(__doc__)
    module_dir, out = Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve()
    sys.path.insert(0, str(module_dir))
    # Every test must pass against the unmodified code before mutation.
    for number in range(1, len(MUTATIONS) + 1):
        probe(number)
    records = []
    for number, (module, old, new, description) in enumerate(MUTATIONS, 1):
        result = subprocess.run([sys.executable, "-B", __file__, "--child", str(module_dir), str(number)],
                                check=False, capture_output=True, text=True, timeout=30)
        status = "KILLED_BUSINESS_ASSERTION" if result.returncode == 10 else (
            "SURVIVED" if result.returncode == 0 else "ERROR_NOT_KILLED")
        records.append({"id": f"M{number:02}", "description": description, "module": module,
                        "status": status, "exit": result.returncode,
                        "stdout": result.stdout, "stderr": result.stderr,
                        "original": old, "replacement": new})
        print(records[-1]["id"], status, flush=True)
    out.mkdir(parents=True, exist_ok=True)
    (out / "mutation-ledger.json").write_text(json.dumps(records, indent=2))
    raise SystemExit(0 if all(r["status"] == "KILLED_BUSINESS_ASSERTION" for r in records) else 1)
