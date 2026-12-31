"""Research-only decision guard. Native capability resolution is supplied by the caller."""
import math
import re

SCHEMA = "pe-rlcd-observation/v1"
FEATURE_SCHEMA = "pe-rlcd-kuhn-features/v1"
ACTIONS = frozenset(("cfr", "cfr_plus"))


def sha256(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def finite_number(value):
    try:
        return type(value) in (float, int) and math.isfinite(value)
    except OverflowError:
        return False


def features(observation):
    """Only decision-time numeric features enter the model."""
    if not isinstance(observation, dict):
        raise ValueError("invalid observation")
    if observation.get("schema") != SCHEMA or observation.get("feature_schema") != FEATURE_SCHEMA:
        raise ValueError("incompatible observation schema")
    values = observation.get("features", {})
    names = ("players", "information_sets", "traversal_seconds", "memory_budget_bytes")
    if set(values) != set(names) or any(not finite_number(values[n]) or values[n] <= 0 for n in names):
        raise ValueError("invalid or missing features")
    if values["players"] != 2 or values["information_sets"] != 12:
        raise ValueError("pilot supports only Kuhn")
    return [values[n] for n in names]


def decide(observation, current_snapshot, candidates, prediction, resolve, requested=None):
    """Resolve before execution. resolve(action) must return an eligible plan or None.

    Plan estimates are checked against the declared budget. Runtime enforcement
    and native resolver binding remain the responsibility of the caller.
    """
    def result(action, reason, plan=None):
        return {"schema": "pe-rlcd-decision/v1", "action": action, "reason": reason, "plan": plan,
                "snapshot_sha256": observation.get("snapshot_sha256") if isinstance(observation, dict) else None}

    try:
        features(observation)
        if not sha256(observation.get("snapshot_sha256")) or observation["snapshot_sha256"] != current_snapshot:
            return result(None, "stale_snapshot")
        seconds = observation["features"]["traversal_seconds"]
        memory = observation["features"]["memory_budget_bytes"]
    except (ValueError, KeyError, TypeError):
        return result(None, "invalid_observation")

    def eligible(action):
        if not isinstance(action, str) or action not in ACTIONS or action not in candidates:
            return None
        try:
            plan = resolve(action)
        except Exception:  # A resolver failure must leave the guard closed.
            return None
        if not isinstance(plan, dict) or plan.get("action") != action or plan.get("eligible") is not True or plan.get("snapshot_sha256") != current_snapshot:
            return None
        cost, ram = plan.get("seconds"), plan.get("memory_bytes")
        if not finite_number(cost) or not finite_number(ram) or cost < 0 or ram < 0 or cost > seconds or ram > memory:
            return None
        return plan

    if requested is not None:
        plan = eligible(requested)
        return result(requested, "requested", plan) if plan else result(None, "requested_ineligible")

    def fallback(reason):
        plan = eligible("cfr")
        return result("cfr", reason, plan) if plan else result(None, "fallback_ineligible")

    if prediction is None:
        return fallback("missing_model")
    if not isinstance(prediction, dict) or not sha256(prediction.get("model_sha256")) or prediction.get("feature_schema") != FEATURE_SCHEMA:
        return fallback("invalid_model")
    if prediction.get("snapshot_sha256") != current_snapshot:
        return fallback("stale_prediction")
    if prediction.get("applicable") is not True:
        return fallback("out_of_distribution")
    if not sha256(prediction.get("calibration_sha256")):
        return fallback("uncalibrated_model")
    scores = prediction.get("success_probabilities")
    if not isinstance(scores, dict) or not scores or any(
        action not in ACTIONS or not finite_number(prob) or not 0 <= prob <= 1
        for action, prob in scores.items()
    ):
        return fallback("invalid_prediction")
    for action in sorted(scores, key=lambda a: (-scores[a], a)):
        plan = eligible(action)
        if plan and scores[action] >= 0.8:
            return result(action, "model", plan)
    return fallback("abstain")
