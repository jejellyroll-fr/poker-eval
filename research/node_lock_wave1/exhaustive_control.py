"""Independent pure-policy enumeration for the three-street lock control."""

import argparse
import hashlib
from fractions import Fraction
from itertools import product
import json
import os
from pathlib import Path
import subprocess  # nosec B404


FOLDS = (0, 40, 49, 50, 51, 55, 59, 60, 61, 64, 65, 66, 70, 80, 90, 100)
TOLERANCE = 1e-8


def policy_value(street, policy, fold):
    """Follow a complete deterministic Hero policy from a chosen street."""
    if street == 0 and policy[0] == 0:
        return Fraction(3)
    if street <= 1 and policy[1] == 0:
        return Fraction(2)
    if policy[2] == 0:
        return Fraction(0)
    # Enumerate the two mutually exclusive river outcomes.
    return fold * 10 + (1 - fold) * -10


def reference(percent):
    fold = Fraction(percent, 100)
    q = []
    for street in range(3):
        actions = []
        for action in (0, 1):
            values = [policy_value(street, policy, fold)
                      for policy in product((0, 1), repeat=3) if policy[street] == action]
            actions.append(max(values))
        q.append(actions)
    return q, max(q[0])


def verify(rows):
    by_fold = {}
    for row in rows:
        percent = round(row["fold"] * 100)
        if percent in by_fold or percent not in FOLDS or abs(row["fold"] - percent / 100) > TOLERANCE:
            raise ValueError("duplicate or unexpected fold")
        by_fold[percent] = row
    if set(by_fold) != set(FOLDS):
        raise ValueError("incomplete native control")
    report = []
    for percent in FOLDS:
        row = by_fold[percent]
        q, root = reference(percent)
        if len(row["q"]) != 3 or len(row["gaps"]) != 3:
            raise ValueError("invalid street count")
        for street, expected in enumerate(q):
            if len(row["q"][street]) != 2:
                raise ValueError("invalid action count")
            measured = row["q"][street]
            checks = [abs(float(a) - b) <= TOLERANCE for a, b in zip(expected, measured)]
            if not all(checks) or not abs(row["gaps"][street] - float(expected[1] - expected[0])) <= TOLERANCE:
                raise ValueError(f"action values or traversal gap differ at {percent}% street {street}")
        if not abs(row["root"] - float(root)) <= TOLERANCE:
            raise ValueError(f"root differs at {percent}%")
        report.append({"fold_percent": percent, "root_bb": str(root),
                       "actions_bb": [[str(v) for v in pair] for pair in q],
                       "optimal_actions": [[i for i, v in enumerate(pair) if v == max(pair)] for pair in q]})
    return report


def run(native):
    env = os.environ.copy()
    env["PE_789_CONTROL_EMIT"] = "1"
    command = [str(Path(native).resolve())]
    # The CLI explicitly accepts a trusted native test executable, without a shell.
    proc = subprocess.run(command, env=env, capture_output=True, text=True, timeout=180, check=True)  # nosec B603  # nosemgrep
    rows = [json.loads(line.removeprefix("CONTROL ")) for line in proc.stdout.splitlines()
            if line.startswith("CONTROL ")]
    return verify(rows)


def file_digest(path):
    """Hash the exact input file used by the report."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", required=True, help="trusted test_multistreet_lock_vector executable")
    args = parser.parse_args()
    fixture = Path(__file__).with_name("common-contract-v1.json")
    print(json.dumps({"units": "incremental BB", "tolerance": TOLERANCE,
                      "fixture_sha256": file_digest(fixture),
                      "native_sha256": file_digest(args.native),
                      "cases": run(args.native)}, indent=2))


if __name__ == "__main__":
    main()
