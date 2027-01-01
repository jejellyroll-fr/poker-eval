"""Freeze a fresh-context solver-only held-out plan before any solve runs."""

from __future__ import annotations

import hashlib
import itertools
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from solver_profile_rows import parse_weighted_range
from solver_profiles import _board_cards

ROOT = Path(__file__).resolve().parents[2]
RESEARCH = ROOT / "research/strategy_generalization"
FIXTURE_PATH = RESEARCH / "fixtures/prospective-heldout-plo4-v1.json"
OUTPUT_PATH = RESEARCH / "results/heldout-prospective-protocol-v1.json"
FREEZE_COMMIT = "0c2bc3fc4f4569bfd8aa3c19979cdfce604256b0"
FROZEN_CANDIDATE_FAMILIES = [
    "native target solver reference", "constant check baseline",
    "constant bet-half-pot baseline",
]


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _board_key(board: str) -> str:
    suits = "cdhs"
    board = "".join(board.replace(",", " ").split())
    cards = [board[index:index + 2] for index in range(0, len(board), 2)]
    return min("".join(sorted(card[0] + suit_map[card[1]] for card in cards))
               for permutation in itertools.permutations(suits)
               for suit_map in [dict(zip(suits, permutation))])


def _range_key(range_text: str) -> tuple[tuple[int, float], ...]:
    """Return the solver-semantic identity of a weighted range.

    Combo order, card order within a four-card hand, whitespace, and equivalent
    numeric notation do not change this key. Invalid ranges fail closed using
    the shared parser used by the research evaluators.
    """
    entries = parse_weighted_range(range_text, "prospective held-out range")
    return tuple(sorted((entry["mask"], entry["weight"]) for entry in entries))


def _validate_profile_cards(profile: dict[str, Any]) -> None:
    """Reject impossible frozen ranges before any solver can be invoked."""
    board = set(_board_cards(profile["board"]))
    ranges = [parse_weighted_range(profile[key], key) for key in ("range0", "range1")]
    for entries in ranges:
        if any(board.intersection(entry["cards"]) for entry in entries):
            raise ValueError("prospective range shares a card with the board")
    if not any(a["weight"] > 0 and b["weight"] > 0 and not (a["mask"] & b["mask"])
               for a in ranges[0] for b in ranges[1]):
        raise ValueError("prospective ranges have no compatible positive joint mass")


def _declared_games(node: Any) -> Iterator[dict[str, Any]]:
    """Yield every mapping of a fixture that declares a board or a range.

    Historical fixtures nest these declarations at different depths.
    """
    if isinstance(node, dict):
        if any(key in node for key in ("board", "range0", "range1")):
            yield node
        for value in node.values():
            yield from _declared_games(value)
    elif isinstance(node, list):
        for value in node:
            yield from _declared_games(value)


def _context_record(profile: dict[str, Any], family: str) -> dict[str, Any]:
    board = _board_key(profile["board"])
    tree_spec = {key: profile[key] for key in (
        "board", "pot", "stack", "invested", "big_blind", "bet_fractions",
        "raise_fractions", "min_raise",
    )}
    return {
        "context_id": profile["profile_id"],
        "split": "held_out",
        "board_key": board,
        "family_key": family,
        "tree_spec_sha256": _digest(_canonical(tree_spec)),
        "range_spec_sha256": _digest((profile["range0"] + "\n" + profile["range1"]).encode()),
        "range_specs": [profile["range0"], profile["range1"]],
        "seed": profile["seed"],
        "solver": {key: profile[key] for key in (
            "algorithm", "iterations", "exploitability_interval", "certify_max_iterations",
        )},
    }


def validate_frozen_protocol(protocol: Any, fixture: dict[str, Any],
                             fixture_sha256: str, fixture_path: str) -> dict[str, Any]:
    """Reject protocol declarations that do not match the hash-bound fixture."""
    if not isinstance(protocol, dict):
        raise TypeError("frozen held-out protocol must be an object")
    if protocol.get("schema") != "pe-555-prospective-heldout-plan/v1":
        raise ValueError("unsupported frozen held-out protocol schema")
    if protocol.get("protocol_id") != "plo4-fresh-river-heldout-2026-01":
        raise ValueError("unsupported frozen held-out protocol ID")
    if protocol.get("freeze_commit") != FREEZE_COMMIT:
        raise ValueError("frozen protocol commit does not match the pre-run freeze")
    if protocol.get("fixture_sha256") != fixture_sha256:
        raise ValueError("frozen fixture hash mismatch")
    if protocol.get("fixture_path") != fixture_path:
        raise ValueError("frozen protocol fixture path does not match the input")
    if protocol.get("freeze_before_solver_run_and_candidate_selection") is not True:
        raise ValueError("protocol does not declare a pre-run freeze")
    generation = protocol.get("candidate_generation")
    if not isinstance(generation, dict):
        raise TypeError("frozen candidate-generation declaration is missing")
    if generation.get("status") != "NOT RUN":
        raise ValueError("frozen protocol candidate status must remain NOT RUN")
    if generation.get("tuning_budget") != 0:
        raise ValueError("frozen held-out protocol must prohibit tuning")
    if generation.get("candidate_families_frozen_before_run") != FROZEN_CANDIDATE_FAMILIES:
        raise ValueError("frozen candidate families do not match the declared baseline set")
    acceptance = protocol.get("acceptance")
    if not isinstance(acceptance, dict) or any(acceptance.get(field) is not True for field in (
        "require_distinct_board_and_range_spec",
        "require_native_tree_and_ordered_range_hashes_after_solve",
        "require_exact_best_response_certificate",
        "no_candidate_selection_using_held_out_metrics",
    )):
        raise ValueError("frozen held-out acceptance declarations are incomplete")
    expected_contexts = [
        _context_record(profile, fixture["tree_family"])
        for profile in fixture.get("profiles", [])
    ]
    if len(expected_contexts) < 2:
        raise ValueError("at least two frozen held-out contexts are required")
    if protocol.get("contexts") != expected_contexts:
        raise ValueError("frozen protocol contexts do not match the hash-bound fixture")
    return protocol


def build_plan(fixture_path: Path | None = None) -> dict[str, Any]:
    fixture_path = (fixture_path or FIXTURE_PATH).resolve()
    fixture = json.loads(fixture_path.read_text())
    old_boards: set[str] = set()
    old_ranges: set[tuple[tuple[int, float], ...]] = set()
    for path in RESEARCH.glob("fixtures/*.json"):
        if path.resolve() == fixture_path:
            continue
        prior = json.loads(path.read_text())
        for game in _declared_games(prior):
            board = game.get("board")
            if isinstance(board, str):
                old_boards.add(_board_key(board))
            old_ranges.update(_range_key(value)
                              for value in (game.get("range0"), game.get("range1"))
                              if isinstance(value, str))
    contexts = []
    prospective_boards: set[str] = set()
    for profile in fixture["profiles"]:
        board = _board_key(profile["board"])
        if board in old_boards:
            raise ValueError(f"prospective board already appears in a historical fixture: {board}")
        if board in prospective_boards:
            raise ValueError(f"prospective contexts share a suit-isomorphic board: {board}")
        prospective_boards.add(board)
        _validate_profile_cards(profile)
        if _range_key(profile["range0"]) in old_ranges or _range_key(profile["range1"]) in old_ranges:
            raise ValueError("prospective range text already appears in a historical fixture")
        contexts.append(_context_record(profile, fixture["tree_family"]))
    if len(contexts) < 2:
        raise ValueError("at least two fresh contexts are required")
    return {
        "schema": "pe-555-prospective-heldout-plan/v1",
        "protocol_id": "plo4-fresh-river-heldout-2026-01",
        "freeze_commit": FREEZE_COMMIT,
        "freeze_before_solver_run_and_candidate_selection": True,
        "fixture_path": fixture_path.relative_to(ROOT).as_posix(),
        "fixture_sha256": _digest(fixture_path.read_bytes()),
        "candidate_generation": {
            "status": "NOT RUN",
            "scope": "solver-only fresh context generation and exact profile certification; no transfer candidate selection or tuning on held-out contexts",
            "candidate_families_frozen_before_run": FROZEN_CANDIDATE_FAMILIES,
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
