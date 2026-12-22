"""Freeze a prospective semantic-transfer evaluation before solving contexts."""

from __future__ import annotations

import hashlib
import itertools
import json
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "research/strategy_generalization/fixtures/prospective-economic-heldout-v1.json"
OUTPUT = ROOT / "research/strategy_generalization/results/prospective-economic-protocol-v1.json"


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def board_key(board: str) -> str:
    suits = "cdhs"
    cards = [board[index:index + 2] for index in range(0, len(board), 2)]
    return min("".join(sorted(card[0] + mapping[card[1]] for card in cards))
               for permutation in itertools.permutations(suits)
               for mapping in [dict(zip(suits, permutation))])


def _cards(text: str) -> list[str]:
    if len(text) % 2:
        raise ValueError(f"invalid card string: {text}")
    cards = [text[index:index + 2] for index in range(0, len(text), 2)]
    if len(set(cards)) != len(cards):
        raise ValueError(f"duplicate card in: {text}")
    return cards


def _weighted_range(range_text: str) -> list[tuple[tuple[str, ...], Decimal]]:
    result: list[tuple[tuple[str, ...], Decimal]] = []
    for entry in range_text.split(","):
        parts = entry.split(":")
        if len(parts) != 2:
            raise ValueError(f"invalid weighted range entry: {entry}")
        hand_text, weight_text = parts
        hand = tuple(_cards(hand_text))
        if len(hand) != 4:
            raise ValueError(f"expected four private cards: {hand_text}")
        if any(card[0] not in "23456789TJQKA" or card[1] not in "cdhs" for card in hand):
            raise ValueError(f"invalid card in holding: {hand_text}")
        try:
            weight = Decimal(weight_text)
        except InvalidOperation as error:
            raise ValueError(f"invalid range weight: {weight_text}") from error
        if not weight.is_finite() or weight < 0:
            raise ValueError(f"range weight must be finite and nonnegative: {weight_text}")
        result.append((hand, weight))
    return result


def _selector(board_cards: list[str], hand: tuple[str, ...]) -> bool:
    """Whether a four-card holding can make quads or a straight flush."""
    rank_index = {rank: index for index, rank in enumerate("23456789TJQKA")}
    for private in itertools.combinations(hand, 2):
        for public in itertools.combinations(board_cards, 3):
            cards = (*private, *public)
            ranks = [card[0] for card in cards]
            if max(ranks.count(rank) for rank in set(ranks)) >= 4:
                return True
            for suit in "cdhs":
                suited = {rank_index[card[0]] for card in cards if card[1] == suit}
                if len(suited) >= 5 and (
                    any(set(range(start, start + 5)) <= suited for start in range(9))
                    or {12, 0, 1, 2, 3} <= suited
                ):
                    return True
    return False


def context_coverage(
    board: str, hero_range: str, opponent_range: str,
) -> dict[str, int | str]:
    """Return structural, weighted, compatible-joint and mass diagnostics."""
    board_cards = _cards(board)
    if len(board_cards) != 5:
        raise ValueError("river selector coverage requires five board cards")
    if len(set(board_cards)) != 5:
        raise ValueError("board cards must be distinct")
    hero = _weighted_range(hero_range)
    opponent = _weighted_range(opponent_range)
    for role, holdings in (("hero", hero), ("opponent", opponent)):
        for hand, _ in holdings:
            if set(hand) & set(board_cards):
                raise ValueError(f"{role} holding collides with board: {''.join(hand)}")
    eligible = [(hand, weight) for hand, weight in hero
                if _selector(board_cards, hand)]
    positive = [(hand, weight) for hand, weight in eligible if weight > 0]
    with localcontext() as context:
        context.prec = 100
        total_joint = Decimal(0)
        eligible_joint = Decimal(0)
        compatible_hero: set[tuple[str, ...]] = set()
        for hero_hand, hero_weight in hero:
            for opponent_hand, opponent_weight in opponent:
                if set(hero_hand) & set(opponent_hand):
                    continue
                mass = hero_weight * opponent_weight
                total_joint += mass
                compatible_hero.add(hero_hand)
                if _selector(board_cards, hero_hand):
                    eligible_joint += mass
        compatible_eligible = {
            hand for hand, weight in positive
            if weight > 0 and hand in compatible_hero and any(
                other_weight > 0 and not (set(hand) & set(other_hand))
                for other_hand, other_weight in opponent
            )
        }
        normalized = (eligible_joint / total_joint
                      if total_joint > 0 else Decimal(0))
    return {
        "structural_eligible_hands": len(eligible),
        "positive_weight_eligible_hands": len(positive),
        "compatible_positive_weight_eligible_hands": len(compatible_eligible),
        "eligible_joint_mass": str(eligible_joint.normalize()),
        "total_compatible_joint_mass": str(total_joint.normalize()),
        "normalized_eligible_joint_mass": str(normalized.normalize()),
    }


def selector_coverage(board: str, range_text: str) -> int:
    """Count structural selector coverage, independent of holding weights."""
    board_cards = _cards(board)
    if len(board_cards) != 5 or len(set(board_cards)) != 5:
        raise ValueError("selector coverage requires five distinct river cards")
    total = 0
    for hand, _ in _weighted_range(range_text):
        if set(hand) & set(board_cards):
            raise ValueError(f"hero holding collides with board: {''.join(hand)}")
        total += int(_selector(board_cards, hand))
    return total


def _known_fixture_keys() -> tuple[set[str], set[str]]:
    old_boards: set[str] = set()
    old_ranges: set[str] = set()
    for path in (ROOT / "research/strategy_generalization/fixtures").glob("*.json"):
        if path == FIXTURE:
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for profile in data.get("profiles", []):
            board = profile.get("board")
            if isinstance(board, str) and len(board) == 10:
                old_boards.add(board_key(board))
            old_ranges.update(value for value in (profile.get("range0"), profile.get("range1"))
                              if isinstance(value, str))
    return old_boards, old_ranges


def build_protocol(fixture: dict[str, Any] | None = None) -> dict[str, Any]:
    raw = FIXTURE.read_bytes()
    fixture = fixture if fixture is not None else json.loads(raw)
    is_v2 = fixture.get("schema", "").endswith("/v2")
    coverages = []
    for context in fixture["contexts"]:
        hero_seat = context.get("hero_seat", 0)
        if is_v2 and "hero_seat" not in context:
            raise ValueError(f"hero_seat is required in v2 context {context['context_id']}")
        if hero_seat not in (0, 1):
            raise ValueError(f"invalid hero_seat in {context['context_id']}")
        if context.get("opponent_seat", 1 - hero_seat) != 1 - hero_seat:
            raise ValueError(f"opponent_seat must be the other seat in {context['context_id']}")
        ranges = [context["range0"], context["range1"]]
        coverage = context_coverage(
            context["board"], ranges[hero_seat], ranges[1 - hero_seat])
        coverages.append((context, coverage))
    if not any(int(coverage["compatible_positive_weight_eligible_hands"]) > 0
               for _, coverage in coverages):
        raise ValueError(
            "frozen selector is ineligible: no positive-weight hero combo has "
            "compatible positive-weight opponent mass; preserve this v1 protocol "
            "as superseded and freeze an eligible v2 fixture before outcomes"
        )
    old_boards, old_ranges = _known_fixture_keys()
    contexts = []
    seen_boards: set[str] = set()
    seen_ranges: set[str] = set()
    for context in fixture["contexts"]:
        key = board_key(context["board"])
        if key in old_boards or key in seen_boards:
            raise ValueError(f"board suit-isomorphism overlap: {context['context_id']}")
        if context["range0"] in old_ranges or context["range1"] in old_ranges:
            raise ValueError(f"range text overlap: {context['context_id']}")
        if context["range0"] in seen_ranges or context["range1"] in seen_ranges:
            raise ValueError(f"reused range text: {context['context_id']}")
        board_cards = {context["board"][i:i + 2] for i in range(0, 10, 2)}
        for range_name in ("range0", "range1"):
            for entry in context[range_name].split(","):
                hand = entry.split(":", 1)[0]
                if any(hand[i:i + 2] in board_cards for i in range(0, len(hand), 2)):
                    raise ValueError(f"range overlaps board: {context['context_id']} {hand}")
        seen_boards.add(key)
        seen_ranges.update((context["range0"], context["range1"]))
        tree_spec = {key: value for key, value in context.items()
                     if key not in {"context_id", "split", "range0", "range1", "seed"}}
        contexts.append({
            "context_id": context["context_id"],
            "split": context["split"],
            "board_suit_isomorphism_key": key,
            "range_spec_sha256": digest((context["range0"] + "\n" + context["range1"]).encode()),
            "tree_spec_sha256": digest(canonical_bytes(tree_spec)),
            "seed": context["seed"],
        })
    splits = {name: sum(row["split"] == name for row in contexts)
              for name in ("development", "validation", "final_test")}
    if any(count == 0 for count in splits.values()):
        raise ValueError("development, validation, and final-test splits are all required")
    for split_name in ("validation", "final_test"):
        positive = any(
            row["split"] == split_name
            and row.get("coverage_expectation", "positive") != "negative_control"
            and int(coverage["compatible_positive_weight_eligible_hands"]) > 0
            for row, coverage in coverages
        )
        if not positive:
            raise ValueError(
                f"required positive {split_name} partition lacks compatible eligible mass"
            )
    if is_v2:
        for split_name in ("development", "validation", "final_test"):
            if not any(row["split"] == split_name
                       and row.get("coverage_expectation") == "positive"
                       and int(coverage["compatible_positive_weight_eligible_hands"]) > 0
                       for row, coverage in coverages):
                raise ValueError(f"positive {split_name} coverage is required")
    return {
        "schema": "pe-555-prospective-economic-protocol/v1",
        "protocol_id": "plo4-semantic-hybrid-heldout-v1",
        "fixture_path": str(FIXTURE.relative_to(ROOT)),
        "fixture_sha256": digest(raw),
        "freeze_before_solver_or_candidate_evaluation": True,
        "splits": splits,
        "candidate_generation": {
            "families": [
                "constant legal-action baselines",
                "native solver average policy",
                "target-fitted category argmax (in-sample control only)",
                "full certified transfer",
                "frozen semantic hybrid rule",
                "blocker-blind and nuts-only controls when supported",
            ],
            "tuning_budget": 0,
            "checkpoint_selection": "fixed by fixture and seed before run",
            "training_on_validation_or_final_test": False,
        },
        "frozen_semantic_rule": {
            "rule_id": "river-quads-check-to-half-pot-transfer-v1",
            "scope": "hero's first-to-act river decision with both check and 0.5-pot bet legal",
            "selector": "all hero combos whose exact Omaha made-hand category is quads or better",
            "replacement": "copy the frozen donor policy's complete action distribution for selected combos",
            "fallback": "retain the frozen target category-argmax distribution when semantic mapping is absent",
            "literal_node_ids_or_private_card_strings_used": False,
        },
        "metrics": [
            "fixed-opponent root EV in chips",
            "worst-case regret over declared frozen models",
            "EV degradation against frozen solver reference",
            "coverage and abstention",
            "decision flips and intervention count",
            "native NashConv only where exact BR certification is supported",
        ],
        "acceptance": {
            "report_all_contexts_individually": True,
            "no_final_test_model_or_candidate_selection": True,
            "require_native_and_independent_ev_agreement": True,
            "require_no_overlap_by_board_isomorphism_or_range_family": True,
            "minimum_context_count_for_generalization_claim": 0,
            "population_profitability_claim": "unsupported",
            "interpretation": "descriptive bounded synthetic evaluation; four contexts cannot support a population or real-world profitability claim",
        },
        "context_manifest": contexts,
        "coverage_preflight": [
            {"context_id": row["context_id"], "split": row["split"], **coverage,
             "realized_intervention_coverage": "NOT_EXECUTED"}
            for row, coverage in coverages
        ],
        "outcomes_inspected_before_freeze": False,
        "execution_status": "NOT EXECUTED",
    }


if __name__ == "__main__":
    OUTPUT.write_text(json.dumps(build_protocol(), indent=2, sort_keys=True) + "\n",
                      encoding="utf-8")
