"""Certify and verify the training policies exported by the semantic audit."""

import argparse
import hashlib
import json
import subprocess  # nosec B404
from pathlib import Path

from native_certificate_contract import validate_native_plo4_certificate
from solver_profiles import canonical_profile_hash
from policy_interventions import _weighted_range_hash

MANIFEST = "research/strategy_generalization/results/fixed-opponent-plo4-v1/plo4-solver-two-raise-1-tree-manifest.json"


def verify_certificate(audit, candidate, model, cert):
    expected_hash = audit["native_joint_policy_hashes"][candidate][model]
    return validate_native_plo4_certificate(cert, expected_tree_hash=audit["tree_hash"],
        expected_strategy_hash=expected_hash, expected_range_hashes=audit["range_hashes"],
        expected_board=audit["board"], expected_root_ev_chips=(None, audit["ev_by_model_chips"][candidate][model]),
        comparison_tolerance_chips=1e-8)


def verify(audit, directory):
    ledger = json.loads((directory / "ledger.json").read_text())
    required = {f"{c}--{m}" for c, models in audit["native_joint_policy_hashes"].items() for m in models}
    if set(ledger) != required:
        raise ValueError("native certificate coverage differs")
    for candidate, models in audit["native_joint_policy_hashes"].items():
        for model in models:
            name = f"{candidate}--{model}"
            raw = (directory / f"{name}.json").read_bytes()
            if hashlib.sha256(raw).hexdigest() != ledger[name]:
                raise ValueError("native certificate digest differs")
            verify_certificate(audit, candidate, model, json.loads(raw))
    return len(required)


def certify(audit, inputs, directory, executable, root):
    hashes = [_weighted_range_hash(text, f"range{i}") for i, text in enumerate(audit["ranges"])]
    if hashes != audit["range_hashes"]:
        raise ValueError("audit range identities differ")
    directory.mkdir(parents=True, exist_ok=False)
    ledger = {}
    for candidate, models in audit["native_joint_policy_hashes"].items():
        for model, expected in models.items():
            name = f"{candidate}--{model}"
            path = inputs / f"{name}.json"
            policy = json.loads(path.read_text())
            if policy.get("strategy_hash") != expected or canonical_profile_hash(policy) != expected:
                raise ValueError("exported joint policy differs")
            # The explicitly selected local solver receives an argument list without a shell.
            raw = subprocess.run([str(executable), "--tree-manifest", MANIFEST,  # nosec B603  # nosemgrep
                "--frozen-strategy", str(path), "--range0", audit["ranges"][0],
                "--range1", audit["ranges"][1]], cwd=root, check=True, capture_output=True).stdout
            verify_certificate(audit, candidate, model, json.loads(raw))
            (directory / f"{name}.json").write_bytes(raw)
            ledger[name] = hashlib.sha256(raw).hexdigest()
    (directory / "ledger.json").write_text(json.dumps(ledger, indent=2, sort_keys=True) + "\n")
    return verify(audit, directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--inputs", type=Path)
    parser.add_argument("--executable", type=Path)
    args = parser.parse_args()
    audit = json.loads(args.audit.read_text())
    root = Path(__file__).resolve().parents[2]
    if args.inputs and args.executable:
        count = certify(audit, args.inputs, args.directory, args.executable.resolve(), root)
    elif not args.inputs and not args.executable:
        count = verify(audit, args.directory)
    else:
        parser.error("--inputs and --executable must be supplied together")
    print(f"Verified {count} native certificates")


if __name__ == "__main__":
    main()
