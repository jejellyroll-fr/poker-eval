"""Freeze a fresh-context solver-only held-out plan before any solve runs."""

from __future__ import annotations

import hashlib
import itertools
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RESEARCH = ROOT / "research/strategy_generalization"
FIXTURE_PATH = RESEARCH / "fixtures/prospective-heldout-plo4-v1.json"
OUTPUT_PATH = RESEARCH / "results/heldout-prospective-protocol-v1.json"
FREEZE_COMMIT = "0c2bc3fc4f4569bfd8aa3c19979cdfce604256b0"


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _board_key(board: str) -> str:
    suits = "cdhs"
    cards = [board[index:index + 2] for index in range(0, len(board), 2)]
    return min("".join(sorted(card[0] + suit_map[card[1]] for card in cards))
               for permutation in itertools.permutations(suits)
               for suit_map in [dict(zip(suits, permutation))])


def build_plan(fixture_path: Path = FIXTURE_PATH) -> dict[str, Any]:
    fixture_path = fixture_path.resolve()
    fixture = json.loads(fixture_path.read_text())
    old_boards: set[str] = set()
    old_ranges: set[str] = set()
    for path in RESEARCH.glob("fixtures/*.json"):
        if path.resolve() == fixture_path:
            continue
        prior = json.loads(path.read_text())
        for profile in prior.get("profiles", []):
            board = profile.get("board")
            if isinstance(board, str):
                old_boards.add(_board_key(board))
            old_ranges.update(value for value in (profile.get("range0"), profile.get("range1"))
                              if isinstance(value, str))
    contexts = []
    for profile in fixture["profiles"]:
        board = _board_key(profile["board"])
        if board in old_boards:
            raise ValueError(f"prospective board already appears in a historical fixture: {board}")
        if profile["range0"] in old_ranges or profile["range1"] in old_ranges:
            raise ValueError("prospective range text already appears in a historical fixture")
        tree_spec = {key: profile[key] for key in (
            "board", "pot", "stack", "invested", "big_blind", "bet_fractions",
            "raise_fractions", "min_raise",
        )}
        contexts.append({
            "context_id": profile["profile_id"],
            "split": "held_out",
            "board_key": board,
            "family_key": fixture["tree_family"],
            "tree_spec_sha256": _digest(_canonical(tree_spec)),
            "range_spec_sha256": _digest((profile["range0"] + "\n" + profile["range1"]).encode()),
            "range_specs": [profile["range0"], profile["range1"]],
            "seed": profile["seed"],
            "solver": {key: profile[key] for key in (
                "algorithm", "iterations", "exploitability_interval", "certify_max_iterations",
            )},
        })
    if len(contexts) < 2:
        raise ValueError("at least two fresh contexts are required")
    return {
        "schema": "pe-555-prospective-heldout-plan/v1",
        "protocol_id": "plo4-fresh-river-heldout-2026-01",
        "freeze_commit": FREEZE_COMMIT,
        "freeze_before_solver_run_and_candidate_selection": True,
        "fixture_path": str(fixture_path.relative_to(ROOT)),
        "fixture_sha256": _digest(fixture_path.read_bytes()),
        "candidate_generation": {
            "status": "NOT RUN",
            "scope": "solver-only fresh context generation and exact profile certification; no transfer candidate selection or tuning on held-out contexts",
            "candidate_families_frozen_before_run": [
                "native target solver reference", "constant check baseline", "constant bet-half-pot baseline",
            ],
            "tuning_budget": 0,
        },
        "acceptance": {
            "require_distinct_board_and_range_spec": True,
            "require_native_tree_and_ordered_range_hashes_after_solve": True,
            "require_exact_best_response_certificate": True,
            "no_candidate_selection_using_held_out_metrics": True,
        },
        "contexts": contexts,
        "checkpoint_lineage_status": "native output and source hashes will be recorded after generation; no prior checkpoint lineage is claimed",
        "training_context_lineage_status": "historical solver checkpoints lack persisted checkpoint identities; no held-out candidate training lineage is claimed",
        "population_claim": "unsupported; bounded synthetic solver contexts only",
    }


def main() -> None:
    OUTPUT_PATH.write_text(json.dumps(build_plan(), indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
