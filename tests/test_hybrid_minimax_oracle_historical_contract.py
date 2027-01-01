"""Check authentic historical minimax artifacts without rewriting them."""
import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RESEARCH = ROOT / "research/strategy_generalization"
sys.path.insert(0, str(RESEARCH))
import verify_hybrid_minimax_oracle as oracle

RESULTS = RESEARCH / "results"


@pytest.mark.parametrize("revision", ["v1", "v2"])
def test_historical_solution_and_matrix(revision):
    matrix_bytes = (RESULTS / f"hybrid-policy-discovery-{revision}" /
                    f"hybrid-policy-ev-matrix-{revision}.json").read_bytes()
    solution = json.loads((RESULTS / f"expanded-minimax-{revision}" /
                           f"mixed-minimax-{revision}.json").read_bytes())
    assert solution["matrix_artifact"]["sha256"] == hashlib.sha256(matrix_bytes).hexdigest()
    result = oracle.verify(json.loads(matrix_bytes), solution)
    assert result["verdict"] == "VERIFIED"
    assert result["matrix_revision"] == revision


@pytest.mark.parametrize("family,revision", [
    ("hybrid-policy-discovery-v3", "v3"),
    ("hybrid-policy-discovery-v3-registry-v2", "v3-registry-v2"),
])
def test_v3_source_revision_is_identified(family, revision):
    source = json.loads((RESULTS / family / "hybrid-policy-ev-matrix-v3.json").read_bytes())
    assert oracle._source_revision(source) == revision
