"""Run fixed_opponent_profile_eval on exported solver-profile row reports.

The exported reports carry no game context, which the node resolver requires.
This entry point reads it from the fixture that declared each profile, checks it
against the report (and against the target tree manifest), and calls the
evaluator on enriched temporary copies. The evaluator itself is left unchanged
because frozen prospective protocols pin its source bytes.

It takes the same arguments as the evaluator, plus optional --source-fixture and
--target-fixture paths.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import fixed_opponent_profile_eval as evaluator
import solver_profile_rows as rows_export
from solver_profiles import SolverProfileError, _require

_CONTEXT_FIELDS = (
    "pot", "stack", "invested", "big_blind", "bet_fractions",
    "raise_fractions", "min_raise", "range0", "range1",
)
_ROWS_FLAGS = (
    ("--identity-source-rows", "--identity-source-profile-id", "source"),
    ("--identity-target-rows", "--identity-target-profile-id", "target"),
    ("--transfer-source-rows", "--transfer-source-profile-id", "source"),
    ("--transfer-target-rows", "--transfer-target-profile-id", "target"),
    ("--target-fit-argmax-rows", "--target-fit-argmax-profile-id", "target"),
)


def default_fixture_path(report_path: Path) -> Path:
    match = re.fullmatch(r"solver-profile-rows-plo4-(v[0-9]+)\.json", report_path.name)
    _require(match is not None,
             f"no default fixture for {report_path.name}; pass it explicitly")
    return _HERE / "fixtures" / f"solver-plo4-profile-rows-{match.group(1)}.json"


def _only(entries: list[dict[str, Any]], profile_id: str, label: str) -> dict[str, Any]:
    matches = [entry for entry in entries if entry.get("profile_id") == profile_id]
    _require(len(matches) == 1, f"expected one {label} profile {profile_id}")
    return matches[0]


def _check_rows(profile: dict[str, Any], spec: dict[str, Any]) -> None:
    """Bind the exported rows to their own hashes and to the fixture ranges."""
    ranges = [rows_export.parse_weighted_range(spec[f"range{seat}"], f"range{seat}")
              for seat in (0, 1)]
    for seat, summary in zip((0, 1), profile["ranges"], strict=True):
        _require(len(ranges[seat]) == summary["declared_combos"] and
                 math.isclose(sum(combo["weight"] for combo in ranges[seat]),
                              summary["declared_weight_sum"], abs_tol=1e-12),
                 f"fixture range{seat} differs from the exported range summary")
    for node in profile["nodes"]:
        rows = node["rows"]
        digest = hashlib.sha256(rows_export.rows_csv_text(rows).encode()).hexdigest()
        _require(node.get("rows_csv_sha256") == f"sha256:{digest}",
                 f"rows differ from rows_csv_sha256 at node {node['node']}")
        # The candidate builders use the row index as the policy combo index.
        _require([(row["hand_mask"], row["hand"]) for row in rows] ==
                 [(combo["mask"], combo["label"]) for combo in ranges[node["player"]]],
                 f"rows are not in range combo order at node {node['node']}")
    _check_reach_weights(profile, ranges)


def _check_reach_weights(profile: dict[str, Any],
                         ranges: list[list[dict[str, Any]]]) -> None:
    """Pin both seats' combo weights to the exported reach.

    Reach at the root is the prior alone, which fixes the root player's weights.
    Reach one action below depends on the other player's prior and the root
    strategy, which fixes the other player's weights.
    """
    nodes = {node["path"]: node for node in profile["nodes"]}
    _require("r" in nodes, "exported rows have no root node")
    root = nodes["r"]
    first, second = root["player"], 1 - root["player"]

    def compatible(own: dict[str, Any], others: list[float],
                   other_range: list[dict[str, Any]]) -> float:
        return sum(mass for mass, other in zip(others, other_range, strict=True)
                   if own["mask"] & other["mask"] == 0)

    weights = [[combo["weight"] for combo in ranges[seat]] for seat in (0, 1)]
    total = sum(own["weight"] * compatible(own, weights[second], ranges[second])
                for own in ranges[first])
    _require(total > 0.0, "fixture ranges have no compatible hand pairs")
    expected = {"r": [own["weight"] * compatible(own, weights[second], ranges[second])
                      / total for own in ranges[first]]}
    for index, action in enumerate(root["action_ids"]):
        path = f"r/{action}"
        if path in nodes and nodes[path]["player"] == second:
            taken = [weight * row["action_probabilities"][index]
                     for weight, row in zip(weights[first], root["rows"], strict=True)]
            expected[path] = [
                own["weight"] * compatible(own, taken, ranges[first]) / total
                for own in ranges[second]]
    _require(len(expected) > 1, "exported rows have no node below the root")
    for path, values in expected.items():
        _require(all(math.isclose(row["reach_weight"], value, abs_tol=1e-12)
                     for row, value in zip(nodes[path]["rows"], values, strict=True)),
                 f"fixture range weights differ from the exported reach at {path}")


def _check_manifest(profile: dict[str, Any], spec: dict[str, Any],
                    manifest: dict[str, Any]) -> None:
    _require(evaluator._board_cards(manifest["board"]) ==
             evaluator._board_cards(spec["board"]) and
             manifest["tree_hash"] == profile["tree"]["hash"] and
             manifest["pot"] == spec["pot"] and
             manifest["stacks"] == [spec["stack"]] * 2 and
             manifest["invested"] == [spec["invested"]] * 2 and
             all(manifest[field] == spec[field] for field in
                 ("big_blind", "min_raise", "bet_fractions", "raise_fractions")),
             "target fixture context differs from the tree manifest")


def report_with_context(report_path: Path, profile_id: str,
                        fixture_path: Path | None = None,
                        manifest: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return the report holding one profile with its checked game context.

    Pot, stack, invested and big blind can only be checked when the profile's
    tree manifest is given. Without it they are the fixture's declaration.
    """
    report = json.loads(report_path.read_text(encoding="utf-8"))
    fixture_path = fixture_path or default_fixture_path(report_path)
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    profile = _only(report["profiles"], profile_id, "report")
    spec = _only(fixture["profiles"], profile_id, "fixture")
    _require(evaluator._board_cards(profile["board"]) ==
             evaluator._board_cards(spec["board"]),
             "fixture board differs from the exported profile")
    _check_rows(profile, spec)
    if manifest is not None:
        _check_manifest(profile, spec, manifest)
    profile["game_context"] = {field: spec[field] for field in _CONTEXT_FIELDS}
    report["profiles"] = [profile]
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    for rows_flag, id_flag, _ in _ROWS_FLAGS:
        parser.add_argument(rows_flag, type=Path)
        parser.add_argument(id_flag)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--source-fixture", type=Path)
    parser.add_argument("--target-fixture", type=Path)
    args, passthrough = parser.parse_known_args(argv)
    fixtures = {"source": args.source_fixture, "target": args.target_fixture}
    with tempfile.TemporaryDirectory(prefix="fixed-opponent-context-") as directory:
        try:
            manifest = None
            if args.manifest is not None:
                passthrough += ["--manifest", str(args.manifest)]
                manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
            for index, (rows_flag, id_flag, role) in enumerate(_ROWS_FLAGS):
                rows_path = getattr(args, rows_flag[2:].replace("-", "_"))
                profile_id = getattr(args, id_flag[2:].replace("-", "_"))
                if profile_id is not None:
                    passthrough += [id_flag, profile_id]
                if rows_path is None:
                    continue
                if profile_id is not None:
                    report = report_with_context(
                        rows_path, profile_id, fixtures[role],
                        manifest if role == "target" else None,
                    )
                    rows_path = Path(directory) / f"rows-{index}.json"
                    rows_path.write_text(json.dumps(report, allow_nan=False),
                                         encoding="utf-8")
                passthrough += [rows_flag, str(rows_path)]
        except (SolverProfileError, OSError, KeyError, TypeError, ValueError) as error:
            print(f"fixed-opponent-transfer-cli: {error}", file=sys.stderr)
            return 2
        return evaluator.main(passthrough)


if __name__ == "__main__":
    raise SystemExit(main())
