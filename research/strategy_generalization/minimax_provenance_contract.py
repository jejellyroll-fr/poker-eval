"""Independent checks of the provenance declared by a minimax solution.

Only JSON documents are inspected here. Physical certificate verification and
the binding to the original matrix bytes are separate operations.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _number(value: Any) -> float:
    _require(type(value) in (int, float), "provenance contains a nonnumeric value")
    try:
        number = float(value)
    except OverflowError as error:
        raise ValueError("provenance contains a nonfinite value") from error
    _require(math.isfinite(number), "provenance contains a nonfinite value")
    return number


def _hashes(value: Any, label: str) -> dict[str, str]:
    _require(isinstance(value, dict) and bool(value)
             and all(isinstance(key, str) and bool(key)
                     and isinstance(digest, str)
                     and re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
                     for key, digest in value.items()),
             f"invalid source {label} policy hashes")
    return value


def _semantic_digest(values: dict, models: set[str]) -> str:
    payload = {
        "candidate_ev_by_model_chips": {
            candidate: {model: _number(values[candidate][model]) for model in sorted(models)}
            for candidate in sorted(values)
        },
        "model_set": sorted(models),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                     allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _policy_rows(matrix: dict, values: dict, models: set[str]) -> tuple[dict, dict, dict]:
    hybrid = _hashes(matrix.get("candidate_policy_hashes"), "hybrid candidate")
    source = _hashes(matrix.get("source_policy_hashes"), "source candidate")
    model_hashes = _hashes(matrix.get("model_policy_hashes"), "model")
    _require(not (hybrid.keys() & source.keys()) and hybrid.keys() | source.keys() == values.keys(),
             "source candidate policy coverage differs")
    _require(model_hashes.keys() == models, "source model policy coverage differs")
    return hybrid, source, model_hashes


def _ledger_count(matrix: dict, values: dict, models: set[str], hybrid: dict) -> int:
    ledger = matrix.get("native_certificates")
    _require(isinstance(ledger, dict) and ledger.get("all_certified") is True,
             "source native certificate ledger is incomplete")
    expected = {(candidate, model) for candidate in hybrid for model in models}
    count = ledger.get("native_certificate_count")
    records = ledger.get("certificates")
    _require(type(count) is int and count == len(expected)
             and isinstance(records, list) and len(records) == count,
             "source native certificate count differs")
    combined = matrix.get("combined_policy_hashes")
    _require(isinstance(combined, dict) and combined.keys() == values.keys()
             and all(isinstance(row, dict) and row.keys() == models for row in combined.values()),
             "source combined policy coverage differs")
    pairs = set()
    deltas = []
    for record in records:
        _require(isinstance(record, dict), "invalid source native certificate record")
        candidate, model = record.get("candidate"), record.get("model")
        _require(isinstance(candidate, str) and isinstance(model, str)
                 and (candidate, model) in expected and (candidate, model) not in pairs,
                 "source native certificate pair differs")
        pairs.add((candidate, model))
        _require(record.get("verdict") == "certified"
                 and record.get("policy_sha256") == combined[candidate][model]
                 and record.get("python_ev_chips") == values[candidate][model],
                 "source native certificate binding differs")
        native = _number(record.get("native_ev_chips"))
        delta = _number(record.get("abs_delta_chips"))
        _require(delta == abs(native - _number(values[candidate][model])) and delta <= 1e-9,
                 "source native certificate delta differs")
        deltas.append(delta)
    _require(pairs == expected and bool(deltas)
             and _number(ledger.get("max_abs_python_vs_native_root_delta_chips")) == max(deltas),
             "source native certificate coverage or maximum delta differs")
    return count


def validate_provenance(matrix: dict[str, Any], solution: dict[str, Any]) -> None:
    """Check versioned provenance against the supplied source JSON document.

    Call only after identifying a versioned matrix. Historical v1/v2 solution
    artifacts predate semantic hashes and scope lists. The byte digest must be
    checked separately by the caller when source bytes are available.
    """
    artifact = solution.get("matrix_artifact")
    _require(isinstance(artifact, dict), "solution is missing matrix artifact binding")
    values = matrix.get("candidate_ev_by_model_chips")
    model_list = matrix.get("model_set")
    _require(isinstance(model_list, list) and bool(model_list)
             and all(isinstance(model, str) for model in model_list),
             "source model identities differ")
    models = set(model_list)
    _require(len(models) == len(model_list) and isinstance(values, dict) and bool(values)
             and all(isinstance(candidate, str) and isinstance(row, dict) and row.keys() == models
                     for candidate, row in values.items()), "source matrix dimensions differ")
    hybrid, source, model_hashes = _policy_rows(matrix, values, models)
    count = _ledger_count(matrix, values, models, hybrid)
    _require(type(artifact.get("native_count")) is int and artifact["native_count"] == count,
             "solution native certificate count differs")
    _require(artifact.get("model_policy_hashes") == model_hashes,
             "solution model policy hashes differ")
    _require(artifact.get("candidate_policy_hashes") == {**hybrid, **source},
             "solution candidate policy hashes differ")
    ledger = matrix["native_certificates"]
    _require(_number(artifact.get("max_native_python_delta_chips"))
             == _number(ledger.get("max_abs_python_vs_native_root_delta_chips")),
             "solution native certificate maximum delta differs")
    modern = matrix.get("schema") in {"pe-hybrid-policy-ev-matrix/v3", "pe-hybrid-policy-ev-matrix/v4"}
    if modern or "semantic_sha256" in artifact:
        _require(artifact.get("semantic_sha256") == _semantic_digest(values, models),
                 "solution matrix semantic digest differs")
    if modern or "native_certificate_scope" in artifact:
        _require(artifact.get("native_certificate_scope") == sorted(hybrid),
                 "solution native certificate scope differs")
    if modern or "source_policy_rows" in artifact:
        _require(artifact.get("source_policy_rows") == sorted(source),
                 "solution source policy rows differ")
