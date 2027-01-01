from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

import verify_native_blocker_certificates as verifier


def _mutating_json_loads(monkeypatch: pytest.MonkeyPatch,
                         mutate: Callable[[dict[str, Any]], None]) -> None:
    original = json.loads

    def loads(value: str | bytes, *args: Any, **kwargs: Any) -> Any:
        document = original(value, *args, **kwargs)
        if isinstance(document, dict) and document.get("schema") == "pe-plo4-tree-certification/v1":
            mutate(document)
        return document

    monkeypatch.setattr(verifier.json, "loads", loads)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_nonfinite_policy_value_mutations_are_rejected(monkeypatch: pytest.MonkeyPatch,
                                                       value: float):
    _mutating_json_loads(
        monkeypatch, lambda cert: cert["policy_value"]["chips"].__setitem__(0, value)
    )
    with pytest.raises(ValueError, match="finite"):
        verifier.verify(ROOT)


def test_extremely_large_numeric_value_is_rejected(monkeypatch: pytest.MonkeyPatch):
    _mutating_json_loads(
        monkeypatch, lambda cert: cert["policy_value"]["chips"].__setitem__(0, 10**10000)
    )
    with pytest.raises(ValueError, match="finite"):
        verifier.verify(ROOT)


def test_rejected_certificate_cannot_be_published_as_verified(monkeypatch: pytest.MonkeyPatch):
    _mutating_json_loads(monkeypatch, lambda cert: cert.__setitem__("verdict", "rejected"))
    with pytest.raises(ValueError, match="verdict"):
        verifier.verify(ROOT)


def test_contradictory_nashconv_is_rejected(monkeypatch: pytest.MonkeyPatch):
    _mutating_json_loads(
        monkeypatch, lambda cert: cert["nashconv"].__setitem__("chips", 999.0)
    )
    with pytest.raises(ValueError, match="NashConv"):
        verifier.verify(ROOT)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda cert: cert.pop("verdict"), "missing certificate fields"),
        (lambda cert: cert.__setitem__("verdict", "rejected"), "verdict"),
        (lambda cert: cert.__setitem__("converged", False), "converged"),
        (lambda cert: cert.__setitem__("mode", "heuristic"), "evaluation mode"),
        (lambda cert: cert.__setitem__("tree_hash", "sha256:stale"), "tree hash"),
        (lambda cert: cert.__setitem__("range_hashes", ["sha256:stale"]), "range hashes"),
        (lambda cert: cert["policy_value"].__setitem__("chips", [1.0]), "exactly 2"),
        (lambda cert: cert["policy_value"]["chips"].__setitem__(0, True), "finite number"),
        (lambda cert: cert["br_gap"]["chips"].__setitem__(0, 9.0), "br_gap player 0"),
        (lambda cert: cert["br_value"]["bb"].__setitem__(0, 999.0), "br_value.bb"),
        (lambda cert: cert["exploitability"].__setitem__("chips", 999.0), "exploitability"),
        (lambda cert: cert["combos"].__setitem__("joint_mass", -1.0), "joint range mass"),
        (lambda cert: cert["normalization"].__setitem__("initial_pot_reference", 999.0), "reference pot"),
        (lambda cert: cert["exactness_scope"].__setitem__("all_legal_deviations", False),
         "exactness scope"),
    ],
)
def test_certificate_field_mutations_fail_closed(monkeypatch: pytest.MonkeyPatch,
                                                 mutate: Callable[[dict[str, Any]], None],
                                                 message: str):
    _mutating_json_loads(monkeypatch, mutate)
    with pytest.raises((TypeError, ValueError), match=message):
        verifier.verify(ROOT)
