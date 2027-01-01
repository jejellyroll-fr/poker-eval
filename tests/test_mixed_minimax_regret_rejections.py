"""Invalid inputs of the mixed minimax-regret solver fail closed (#555)."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

import mixed_minimax_regret as regret

MATRIX = {"a": {"m0": 1.0, "m1": 0.0}, "b": {"m0": 0.0, "m1": 1.0}}


@pytest.mark.parametrize("value,error,message", [
    (True, TypeError, "must be a numeric value"),
    ("1.0", TypeError, "must be a numeric value"),
    (None, TypeError, "must be a numeric value"),
    (float("nan"), ValueError, "must be finite numeric"),
    (float("inf"), ValueError, "must be finite numeric"),
    (10 ** 400, ValueError, "outside the finite float range"),
    (2 ** 53 + 1, ValueError, "not exactly representable as binary64"),
])
def test_unusable_ev_is_rejected_for_its_own_reason(value, error, message):
    with pytest.raises(error, match=re.escape(message)):
        regret.solve_mixed_minimax_regret({"a": {"m0": value}, "b": {"m0": 0.0}})


@pytest.mark.parametrize("matrix", [None, {}, [("a", {"m0": 1.0})]])
def test_unusable_matrix_is_rejected(matrix):
    with pytest.raises(ValueError, match="nonempty mapping"):
        regret.solve_mixed_minimax_regret(matrix)


@pytest.mark.parametrize("models", [[], ["m0", "m0"]])
def test_unusable_model_ids_are_rejected(models):
    with pytest.raises(ValueError, match="nonempty and unique"):
        regret.solve_mixed_minimax_regret(MATRIX, models=models)


@pytest.mark.parametrize("tolerances", [
    {"abs_tol": -1e-9}, {"rel_tol": -1e-9},
    {"abs_tol": float("nan")}, {"rel_tol": float("inf")},
])
def test_unusable_tolerances_are_rejected(tolerances):
    with pytest.raises(ValueError, match="tolerances must be finite and nonnegative"):
        regret.solve_mixed_minimax_regret(MATRIX, **tolerances)


def test_hash_bound_artifact_with_another_schema_is_rejected(tmp_path, monkeypatch):
    path = tmp_path / "matrix.json"
    path.write_text(json.dumps({"schema": "other", "candidate_ev_by_model_chips": MATRIX}))
    monkeypatch.setattr(regret, "HISTORICAL_MATRIX_SHA256",
                        hashlib.sha256(path.read_bytes()).hexdigest())
    with pytest.raises(ValueError, match="unsupported historical"):
        regret.load_historical_matrix(path)


def test_result_is_identical_across_runs_and_insertion_orders():
    first = regret.solve_mixed_minimax_regret(MATRIX)
    reordered = {name: dict(reversed(list(MATRIX[name].items()))) for name in ("b", "a")}
    second = regret.solve_mixed_minimax_regret(reordered)
    dump = lambda value: json.dumps(value, sort_keys=True, allow_nan=False)
    assert dump(first) == dump(second)
