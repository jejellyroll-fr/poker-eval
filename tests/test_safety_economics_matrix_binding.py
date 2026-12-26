"""Each committed safety-economics report must bind a committed EV matrix (#555)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "research/strategy_generalization/results"
REPORTS = sorted(RESULTS.glob("safety-constrained-economics*/safety-constrained-economics-*.json"))


def test_the_inventory_is_not_empty():
    assert REPORTS


@pytest.mark.parametrize("path", REPORTS, ids=lambda p: p.parent.name)
def test_report_source_matrix_digest_matches_the_named_file(path):
    source = json.loads(path.read_text())["source_matrix"]
    directory = (ROOT / source["path"]).parent
    # A superseded generation may be preserved beside the current file.
    digests = {hashlib.sha256(matrix.read_bytes()).hexdigest()
               for matrix in directory.glob("hybrid-policy-ev-matrix-*.json")}
    assert source["sha256"] in digests
