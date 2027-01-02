"""Verify held-out native certificates against the semantic transfer report."""

import argparse
import hashlib
import json
import math
from pathlib import Path

from solver_profiles import canonical_profile_hash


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
        if (canonical_profile_hash(policy) != expected_hash
                or policy["strategy_hash"] != expected_hash
                or cert["strategy_hash"] != expected_hash
                or cert["tree_hash"] != report["heldout_tree"]
                or cert["range_hashes"] != policy["range_hashes"]
                or cert["verdict"] != "certified"
                or not cert["exactness_scope"]["all_legal_deviations"]):
            raise ValueError(f"{label}: certificate identity or scope differs")
        kind, opponent = label.split("-", 1)
        expected = report[f"heldout_{'baseline_ev' if kind == 'baseline' else 'ev'}"][opponent]
        measured = cert["policy_value"]["chips"][1]
        if not math.isfinite(measured) or abs(expected - measured) > 1e-8:
            raise ValueError(f"{label}: native and Python EV differ")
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
