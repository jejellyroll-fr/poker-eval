#!/usr/bin/env python3
"""Check lane A weighted ranges and the versioned multi-size PLO4 river tree.

Issue #629.  Runs the CLI with an explicit asymmetric weighted example,
validates the emitted tree/range manifest and checks that invalid range and
tree declarations are rejected.  It also compares the published 20bb/80bb
manifest when it is present in the checkout.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile

BOARD = "Ks9d4c2hTs"
RANGE0 = "AsAhKdQd:2,AsKhQcJc:0.5,QcQdJcJd:0,KcKd7h6h:1.5"
RANGE1 = "AhAcQdJd:1,KhQhJhTh:2,AcAd7c6c:1,9s9h8s7s:1"
BASE = [
    "--pot", "20",
    "--stack", "80",
    "--invested", "0",
    "--big-blind", "2",
    "--bet-fractions", "0.5,1",
    "--min-raise", "2",
    "--combos", "8",
    "--iterations", "2",
    "--exploitability-interval", "2",
    "--range0", RANGE0,
    "--range1", RANGE1,
]


def run(solver, args):
    completed = subprocess.run(
        [solver] + args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=90,
    )
    return completed


def check_manifest(manifest, report):
    errors = []
    if manifest.get("schema") != "pe-plo4-river-tree/v1":
        errors.append("manifest schema")
    if manifest.get("version") != 1:
        errors.append("manifest version")
    if manifest.get("seats") != 2:
        errors.append("manifest seats")
    if manifest.get("tree_hash") != report["tree"]["hash"]:
        errors.append("manifest/report tree hash mismatch")
    if manifest["tree_nodes"]["decisions"] != 24:
        errors.append(
            "expected 24 decision nodes, got %s"
            % manifest["tree_nodes"]["decisions"]
        )
    if report["tree"]["decisions"] != 24:
        errors.append("report decision count")
    for index in (0, 1):
        if manifest["ranges"][index]["hash"] != report["range_hashes"][index]:
            errors.append("range %d hash mismatch" % index)
    if manifest["ranges"][0]["declared_combos"] != 4:
        errors.append("range 0 combo count")
    if manifest["ranges"][0]["live_combos"] != 3:
        errors.append("range 0 live combo count")
    if manifest["ranges"][1]["declared_combos"] != 4:
        errors.append("range 1 combo count")

    total_chips = manifest["pot"] + manifest["stacks"][0] + manifest["stacks"][1]
    nodes = manifest["nodes"]
    if len(nodes) != manifest["tree_nodes"]["total"]:
        errors.append("manifest node count")
    for node in nodes:
        if node["terminal"]:
            if node["terminal_kind"] == "fold":
                payoff = node["payoff"]
                expected = (
                    node["pot"]
                    - node["invested"][0]
                    - node["invested"][1]
                    - node["rake"]
                )
                if abs(payoff[0] + payoff[1] - expected) > 1e-9:
                    errors.append("fold payoff not conserved at node %d" % node["id"])
            continue
        chips = sum(node["stacks"]) + node["pot"]
        if abs(chips - total_chips) > 1e-9:
            errors.append("chips not conserved at node %d" % node["id"])
        ids = [action["id"] for action in node["actions"]]
        if len(ids) != len(set(ids)):
            errors.append("duplicate action id at node %d" % node["id"])
        for action in node["actions"]:
            if not action["id"]:
                errors.append("empty action id at node %d" % node["id"])
            if action["child"] >= len(nodes):
                errors.append("bad child id at node %d" % node["id"])
            if action["amount"] > node["stacks"][node["player"]] + 1e-9:
                errors.append("stack cap ignored at node %d" % node["id"])
    root = nodes[0]
    if [action["id"] for action in root["actions"]] != [
        "check", "bet:0.5", "bet:1"
    ]:
        errors.append("root action ids")
    if [round(action["amount"], 12) for action in root["actions"]] != [0, 10, 20]:
        errors.append("root action amounts")
    return errors


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--solver", required=True)
    parser.add_argument(
        "--manifest",
        default=os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(
                os.path.abspath(__file__)))),
            "docs", "cfr", "research",
            "plo4_river_multi_size_manifest.json",
        ),
    )
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        manifest_path = os.path.join(tmp, "manifest.json")
        completed = run(args.solver, BASE + ["--tree-manifest", manifest_path])
        if completed.returncode != 0:
            print("lane A multi-size run failed:", completed.stderr)
            return 1
        report = json.loads(completed.stdout)
        with open(manifest_path, "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        errors = check_manifest(manifest, report)
        if os.path.exists(args.manifest):
            with open(args.manifest, "r", encoding="utf-8") as handle:
                published = json.load(handle)
            if published.get("tree_hash") != manifest["tree_hash"]:
                errors.append("published manifest tree hash is stale")
            if [entry.get("hash") for entry in published.get("ranges", [])] != [
                entry.get("hash") for entry in manifest["ranges"]
            ]:
                errors.append("published manifest range hashes are stale")
            if published != manifest:
                errors.append("published manifest differs from fresh output")
        if errors:
            print("lane A multi-size manifest errors:")
            for error in errors:
                print(" -", error)
            return 1

    invalid_cases = [
        (["--range0", "AsAhKdQd,AsAhKdQd"], "duplicate combo"),
        (["--range0", "AsAhKdQd:nan"], "NaN weight"),
        (["--range0", "AsAhKdQd:inf"], "infinite weight"),
        (["--range0", "AsAhKdQd:-1"], "negative weight"),
        (["--range0", "AsKsQdJd"], "board conflict"),
        (["--range0", "AsAhKdQd:0"], "no positive weight"),
        (["--bet-fractions", "0.001", "--min-raise", "5"], "illegal opening bet"),
        (["--bet-fractions", "0.5", "--tree-version", "2"], "bad version"),
    ]
    for extra, label in invalid_cases:
        completed = run(args.solver, BASE + extra)
        if completed.returncode == 0:
            print("expected rejection for", label)
            return 1

    # Legacy one-size fixture: the legacy tree and the equivalent
    # one-fraction tree must produce the same solve measurements.
    legacy_ranges = [
        "--range0", "AsAhKdQd:1,AsKhQcJc:1,QcQdJcJd:1,KcKd7h6h:1",
        "--range1", "AhAcQdJd:1,KhQhJhTh:1,AcAd7c6c:1,9s9h8s7s:1",
    ]
    common = [
        "--pot", "63", "--stack", "68.5", "--invested", "0",
        "--big-blind", "2", "--combos", "4", "--iterations", "20",
        "--exploitability-interval", "20",
    ] + legacy_ranges
    legacy = run(args.solver, common + ["--bet-size", "63"])
    tree = run(
        args.solver,
        common + [
            "--bet-fractions", "1", "--raise-fractions", "none",
            "--min-raise", "63", "--no-short-all-in",
        ],
    )
    if legacy.returncode != 0 or tree.returncode != 0:
        print("legacy fixture run failed")
        return 1
    legacy_report = json.loads(legacy.stdout)
    tree_report = json.loads(tree.stdout)
    if tree_report["tree"]["decisions"] != 4:
        print("legacy-equivalent tree must have four decisions")
        return 1
    for key in ("nash_conv", "exploitability_chips"):
        if abs(legacy_report["metrics"][key] - tree_report["metrics"][key]) > 1e-9:
            print("legacy and tree measurements differ for", key)
            return 1
    if legacy_report["metrics"]["br_gap"] != tree_report["metrics"]["br_gap"]:
        print("legacy and tree BR gaps differ")
        return 1

    # Empty legal support: both ranges contain only hands blocked by the other.
    empty = [
        "--pot", "20", "--stack", "80", "--big-blind", "2",
        "--bet-fractions", "0.5,1", "--min-raise", "2",
        "--combos", "1", "--iterations", "2",
        "--exploitability-interval", "2",
        "--range0", "AsAhKdQd:1",
        "--range1", "AsKhQcJc:1",
    ]
    completed = run(args.solver, empty)
    if completed.returncode == 0:
        print("expected rejection for empty legal support")
        return 1

    print("check_lane_a_multi_size: weighted ranges and 24-decision tree agree")
    return 0


if __name__ == "__main__":
    sys.exit(main())
