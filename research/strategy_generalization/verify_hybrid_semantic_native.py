"""Verify held-out native certificates against the semantic transfer report."""

import argparse
import hashlib
import json
import math
from pathlib import Path

from solver_profiles import canonical_profile_hash
from native_certificate_contract import validate_native_plo4_certificate
from policy_interventions import _weighted_range_hash


def validate_joint_certificate(policy, certificate, tree, ranges, board, expected):
    if type(expected) not in (int, float) or not math.isfinite(expected):
        raise ValueError("expected seat-one EV must be finite")
    hashes = [_weighted_range_hash(text, f"range{seat}") for seat, text in enumerate(ranges)]
    identity = canonical_profile_hash(policy)
    if (policy.get("strategy_hash") != identity or policy.get("tree_hash") != tree
            or policy.get("range_hashes") != hashes or sorted(policy.get("board", [])) != sorted(board)):
        raise ValueError("joint policy context differs")
    return validate_native_plo4_certificate(certificate, expected_tree_hash=tree,
        expected_strategy_hash=identity, expected_range_hashes=hashes, expected_board=board,
        expected_root_ev_chips=(None, expected), comparison_tolerance_chips=1e-8)


def verify(report, directory):
    results = {}
    required = {f"{kind}-{opponent}" for kind in ("baseline", "selected")
                for opponent in ("target_solver", "certified_transfer")}
    if set(report["heldout_joint_policy_hashes"]) != required:
        raise ValueError("held-out certificate ledger is incomplete")
    for label, expected_hash in report["heldout_joint_policy_hashes"].items():
        policy_path = directory / "policies" / f"{label}.json"
        certificate_path = directory / "certificates" / f"{label}.json"
        policy = json.loads(policy_path.read_text())
        raw = certificate_path.read_bytes()
        cert = json.loads(raw)
        if policy["strategy_hash"] != expected_hash:
            raise ValueError(f"{label}: certificate identity or scope differs")
        kind, opponent = label.split("-", 1)
        expected = report[f"heldout_{'baseline_ev' if kind == 'baseline' else 'ev'}"][opponent]
        checked = validate_joint_certificate(policy, cert, report["heldout_tree"],
            report["heldout_ranges"], policy["board"], expected)
        measured = checked["policy_value_chips"][1]
        results[label] = {"certificate_sha256": hashlib.sha256(raw).hexdigest(),
                          "native_ev": measured, "absolute_difference": abs(expected - measured)}
    return {"schema": "pe-hybrid-semantic-native-check/v1", "cases": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = verify(json.loads(args.report.read_text()), args.directory)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
