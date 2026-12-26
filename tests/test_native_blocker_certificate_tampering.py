"""Every identity, shape and provenance check of the blocker certificate
verifier rejects a tampered certificate or manifest (#555)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))
sys.path.insert(0, str(ROOT / "tests"))

import verify_native_blocker_certificates as verifier
from test_native_blocker_certificate_validation import _mutating_json_loads


def _set(*path, value):
    def mutate(cert):
        for key in path[:-1]:
            cert = cert[key]
        cert[path[-1]] = value
    return mutate


CERTIFICATE_CASES = [
    ("issue must be an integer", _set("issue", value="632")),
    ("unsupported certificate schema or producer", _set("schema", value="x")),
    ("unsupported certificate schema or producer", _set("generated_by", value="x")),
    ("unsupported certificate schema or producer", _set("issue", value=1)),
    ("unsupported game/variant/public context", _set("game_scope", value="NLHE river")),
    ("policy revision/averaging", _set("averaging", value="current_policy")),
    ("unsupported numeric encoding", _set("quantization", value="float32")),
    ("strategy hash mismatch", _set("strategy_hash", value="sha256:stale")),
    ("board must be a string", _set("board", value=None)),
    ("board/public context mismatch", _set("board", value="2c2d2h2s3c")),
    ("combos must be an object", _set("combos", value=[])),
    ("must contain exactly 2 integers", _set("combos", "declared", value=[1])),
    ("combo counts disagree", _set("combos", "live", value=[0, 0])),
    ("invalid combo width", _set("combos", "width", value=5)),
    ("invalid player count/BR iteration", _set("br_iterations", value=[0, 1])),
    ("certification cost must be an object",
     _set("exactness_scope", "certification_cost", value=None)),
    ("exactness cost/iteration mismatch",
     _set("exactness_scope", "certification_cost", "br_iterations", value=[999, 999])),
    ("exactness tree dimensions mismatch",
     _set("exactness_scope", "certification_cost", "decision_nodes", value=0)),
    ("input provenance must be an object", _set("input", value=None)),
    ("input provenance mismatch", _set("input", "frozen_strategy", value="other.json")),
    ("input provenance mismatch", _set("input", "tree_manifest", value="other.json")),
    ("exceed solver configuration", _set("input", "max_iterations", value=0)),
    ("policy_value.chips must contain exactly 2", _set("policy_value", value=None)),
    ("normalization must be an object", _set("normalization", value=None)),
    ("unsupported value normalization", _set("normalization", "unit", value="bb")),
]


@pytest.mark.parametrize("message,mutate", CERTIFICATE_CASES)
def test_tampered_certificate_is_rejected_for_its_own_reason(monkeypatch, message, mutate):
    _mutating_json_loads(monkeypatch, mutate)
    with pytest.raises((TypeError, ValueError), match=re.escape(message)):
        verifier.verify(ROOT)


@pytest.mark.parametrize("message,changes", [
    ("invalid unit normalization", {"big_blind": 0}),
    ("rake configuration is missing", {"rake": None}),
    ("invalid rake configuration", {"rake": {"fraction": 2.0, "cap": 0.0}}),
    ("payoff conservation is unsupported", {"rake": {"fraction": 0.05, "cap": 1.0}}),
])
def test_unusable_manifest_is_rejected(monkeypatch, message, changes):
    original = verifier.load_declared_fixture

    def load(root):
        target, rows, manifest, ranges = original(root)
        return target, rows, {**manifest, **changes}, ranges

    monkeypatch.setattr(verifier, "load_declared_fixture", load)
    with pytest.raises((TypeError, ValueError), match=re.escape(message)):
        verifier.verify(ROOT)
