"""Freeze a prospective semantic-transfer evaluation before solving contexts."""

from __future__ import annotations

import hashlib
import itertools
import json
from collections.abc import Iterator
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


def canonical_range_family(range_text: str) -> tuple[tuple[tuple[str, ...], str], ...]:
    """Normalize order, card order, duplicate holdings and global scale."""
    combined: dict[tuple[str, ...], Decimal] = {}
    for hand, weight in _weighted_range(range_text):
        canonical_hand = tuple(sorted(hand, key=lambda card: (card[0], card[1])))
        combined[canonical_hand] = combined.get(canonical_hand, Decimal(0)) + weight
    total = sum(combined.values(), Decimal(0))
    if total <= 0:
        raise ValueError("a weighted range must have positive total mass")
    with localcontext() as context:
        context.prec = 100
        return tuple(sorted(
            (hand, str((weight / total).normalize()))
            for hand, weight in combined.items()
        ))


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


def _known_fixture_keys(
    exclude_path: Path = FIXTURE,
) -> tuple[set[str], set[tuple[tuple[str, ...], str]]]:
    old_boards: set[str] = set()
    old_ranges: set[tuple[tuple[str, ...], str]] = set()
    for path in (ROOT / "research/strategy_generalization/fixtures").glob("*.json"):
        if path.resolve() == exclude_path.resolve():
            continue
        # The v21 artifacts are descendants of this protocol, not historical
        # inputs. Counting them would make validation depend on later PRs.
        if path.name.startswith(("prospective-economic-factorial-v21-",
                                 "prospective-economic-v21-")):
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for game in _declared_games(data):
            board = game.get("board")
            if isinstance(board, str):
                board = "".join(board.replace(",", " ").split())
                if len(board) == 10:
                    old_boards.add(board_key(board))
            for value in (game.get("range0"), game.get("range1")):
                if isinstance(value, str):
                    try:
                        old_ranges.add(canonical_range_family(value))
                    except ValueError:
                        continue
    return old_boards, old_ranges


def build_protocol(fixture: dict[str, Any] | None = None) -> dict[str, Any]:
    raw = (FIXTURE.read_bytes() if fixture is None else
           (json.dumps(fixture, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    fixture = json.loads(raw) if fixture is None else fixture
    is_v2 = fixture.get("schema", "").endswith("/v2")
    version = "v2" if is_v2 else "v1"
    default_candidate_generation = {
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
    }
    default_opponent_models = {
        "families": ["native_solver", "passive_check_call", "overfold", "underfold"],
        "provenance": "constructed stress models, not observed population behavior",
    }
    coverages = []
    seen_seeds: set[int] = set()
    seen_ancestry: set[str] = set()
    seen_context_ids: set[str] = set()
    for context in fixture["contexts"]:
        context_id = context["context_id"]
        if context_id in seen_context_ids:
            raise ValueError(f"duplicate context id: {context_id}")
        seen_context_ids.add(context_id)
        hero_seat = context.get("hero_seat", 0)
        if is_v2 and "hero_seat" not in context:
            raise ValueError(f"hero_seat is required in v2 context {context['context_id']}")
        if hero_seat not in (0, 1):
            raise ValueError(f"invalid hero_seat in {context['context_id']}")
        if context.get("opponent_seat", 1 - hero_seat) != 1 - hero_seat:
            raise ValueError(f"opponent_seat must be the other seat in {context['context_id']}")
        if is_v2:
            if context.get("first_to_act") not in (0, 1):
                raise ValueError(f"invalid first_to_act in {context_id}")
            if context["first_to_act"] != hero_seat:
                raise ValueError(f"hero must be first to act in frozen scope: {context_id}")
            if context.get("action_history_identity") != "river_root_unopened_hero_to_act":
                raise ValueError(f"unsupported action history identity in {context_id}")
            if context.get("semantic_decision_scope") != "river_root_check_or_50_percent_pot_bet":
                raise ValueError(f"unsupported semantic decision scope in {context_id}")
            action_mapping = context.get("eligible_action_mapping", {})
            if action_mapping != {"check": "check", "bet": "bet:0.5"}:
                raise ValueError(f"unsupported or incomplete action mapping in {context_id}")
            if context.get("seed") in seen_seeds:
                raise ValueError(f"duplicate solver seed: {context_id}")
            seen_seeds.add(context["seed"])
            ancestry = context.get("checkpoint_ancestry_id")
            if not ancestry or ancestry in seen_ancestry:
                raise ValueError(f"missing or duplicate checkpoint ancestry: {context_id}")
            seen_ancestry.add(ancestry)
        ranges = [context["range0"], context["range1"]]
        coverage = context_coverage(
            context["board"], ranges[hero_seat], ranges[1 - hero_seat])
        if is_v2:
            expectation = context.get("coverage_expectation")
            eligible_mass = Decimal(str(coverage["eligible_joint_mass"]))
            if expectation == "positive":
                if (int(coverage["structural_eligible_hands"]) == 0
                        or int(coverage["positive_weight_eligible_hands"]) == 0
                        or int(coverage["compatible_positive_weight_eligible_hands"]) == 0
                        or eligible_mass <= 0):
                    raise ValueError(
                        f"positive context {context['context_id']} lacks compatible eligible mass"
                    )
            elif expectation == "negative_control":
                if (int(coverage["compatible_positive_weight_eligible_hands"]) != 0
                        or eligible_mass != 0):
                    raise ValueError(
                        f"negative_control {context['context_id']} has eligible mass"
                    )
            else:
                raise ValueError(
                    f"invalid coverage_expectation in {context['context_id']}"
                )
        coverages.append((context, coverage))
    if not any(int(coverage["compatible_positive_weight_eligible_hands"]) > 0
               for _, coverage in coverages):
        raise ValueError(
            "frozen selector is ineligible: no positive-weight hero combo has "
            "compatible positive-weight opponent mass; preserve this v1 protocol "
            "as superseded and freeze an eligible v2 fixture before outcomes"
        )
    excluded_fixture = ROOT / fixture.get("fixture_path", str(FIXTURE.relative_to(ROOT)))
    old_boards, old_ranges = _known_fixture_keys(excluded_fixture)
    contexts = []
    seen_boards: set[str] = set()
    seen_ranges: set[tuple[tuple[str, ...], str]] = set()
    historical_hands = {hand for family in old_ranges for hand, _ in family}
    seen_hands: set[tuple[str, ...]] = set()
    for context in fixture["contexts"]:
        key = board_key(context["board"])
        if key in old_boards or key in seen_boards:
            raise ValueError(f"board suit-isomorphism overlap: {context['context_id']}")
        range0_family = canonical_range_family(context["range0"])
        range1_family = canonical_range_family(context["range1"])
        if range0_family in old_ranges or range1_family in old_ranges:
            raise ValueError(f"range text overlap: {context['context_id']}")
        if range0_family in seen_ranges or range1_family in seen_ranges:
            raise ValueError(f"reused range text: {context['context_id']}")
        if is_v2:
            hands = {hand for family in (range0_family, range1_family) for hand, _ in family}
            if hands & historical_hands:
                raise ValueError(f"historical holding overlap: {context['context_id']}")
            if hands & seen_hands:
                raise ValueError(f"reused holding across contexts: {context['context_id']}")
            seen_hands.update(hands)
        board_cards = {context["board"][i:i + 2] for i in range(0, 10, 2)}
        for range_name in ("range0", "range1"):
            for entry in context[range_name].split(","):
                hand = entry.split(":", 1)[0]
                if any(hand[i:i + 2] in board_cards for i in range(0, len(hand), 2)):
                    raise ValueError(f"range overlaps board: {context['context_id']} {hand}")
        seen_boards.add(key)
        seen_ranges.update((range0_family, range1_family))
        tree_spec = {key: value for key, value in context.items()
                     if key not in {"context_id", "split", "range0", "range1", "seed"}}
        contexts.append({
            "context_id": context["context_id"],
            "split": context["split"],
            "board_suit_isomorphism_key": key,
            "range_spec_sha256": digest(canonical_bytes({
                "range0": range0_family,
                "range1": range1_family,
            })),
            "tree_spec_sha256": digest(canonical_bytes(tree_spec)),
            "seed": context["seed"],
            "hero_seat": context.get("hero_seat", 0),
            "opponent_seat": context.get("opponent_seat", 1),
            "checkpoint_ancestry_id": context.get("checkpoint_ancestry_id"),
            "action_history_identity": context.get("action_history_identity"),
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
        if len(coverages) != 12 or any(count != 4 for count in splits.values()):
            raise ValueError("v2 requires exactly four independent contexts per split")
        generation = fixture.get("candidate_generation", {})
        for field in ("donor_policy_id", "fallback_policy_id", "procedure_id"):
            if not generation.get(field):
                raise ValueError(f"v2 candidate-generation field is required: {field}")
        for field in ("donor_policy_sha256", "fallback_policy_sha256",
                      "donor_source_artifact_sha256", "procedure_sha256",
                      "semantic_mapper_source_sha256"):
            value = generation.get(field, "").removeprefix("sha256:")
            if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
                raise ValueError(f"invalid v2 SHA-256 binding: {field}")
        for split_name in ("development", "validation", "final_test"):
            for expectation in ("positive", "negative_control"):
                count = sum(row["split"] == split_name
                            and row["coverage_expectation"] == expectation
                            for row, _ in coverages)
                if count != 2:
                    raise ValueError(f"v2 requires two {expectation} contexts in {split_name}")
            if not any(row["split"] == split_name
                       and row.get("coverage_expectation") == "positive"
                       and int(coverage["compatible_positive_weight_eligible_hands"]) > 0
                       for row, coverage in coverages):
                raise ValueError(f"positive {split_name} coverage is required")
    return {
        "schema": f"pe-555-prospective-economic-protocol/{version}",
        "protocol_id": f"plo4-semantic-hybrid-heldout-{version}",
        "fixture_path": fixture.get(
            "fixture_path", str(FIXTURE.relative_to(ROOT))),
        "fixture_sha256": digest(raw),
        "freeze_before_solver_or_candidate_evaluation": True,
        "splits": splits,
        "candidate_generation": fixture.get(
            "candidate_generation", default_candidate_generation),
        "opponent_models": fixture.get("opponent_models", default_opponent_models),
        "sample_design": fixture.get("sample_design"),
        "mixture_selection": fixture.get("mixture_selection"),
        "frozen_semantic_rule": {
            "rule_id": f"river-quads-check-to-half-pot-transfer-{version}",
            "scope": "hero's first-to-act river decision with both check and 0.5-pot bet legal",
            "selector": "all hero combos whose exact Omaha made-hand category is quads or better",
            "replacement": "copy the frozen donor policy's complete action distribution for selected combos",
            "fallback": "retain the frozen target category-argmax distribution when semantic mapping is absent",
            "hero_seat": "explicit per context; opponent_seat is the other seat",
            "action_mapping": "explicit check and legal 0.5-pot bet identity per context",
            "literal_node_ids_or_private_card_strings_used": False,
        },
        "metrics": [
            "fixed-opponent root EV in chips",
            "worst-case regret over declared frozen models",
            "EV degradation against frozen solver reference",
            "coverage and abstention",
            "decision flips and intervention count",
            "compatible opponent mass and raw removed/calling/folding/raising mass",
            "conditional opponent call/fold/raise probabilities",
            "stronger/weaker/tie/bluff-catcher opponent mass",
            "reach-weighted response distributions",
            "matched counterfactual and factorial interaction effects",
            "complexity and economic-loss frontier",
            "native NashConv only where exact BR certification is supported",
        ],
        "acceptance_thresholds": {
            "native_independent_root_ev_max_abs_delta_chips": 1e-10,
            "positive_context_minimum_compatible_eligible_hands": 1,
            "negative_control_max_eligible_joint_mass": "0",
            "validation_or_final_test_candidate_tuning": 0,
        },
        "acceptance": {
            "report_all_contexts_individually": True,
            "no_final_test_model_or_candidate_selection": True,
            "require_native_and_independent_ev_agreement": True,
            "require_no_overlap_by_board_isomorphism_or_range_family": True,
            "minimum_context_count_for_generalization_claim": 12 if is_v2 else 0,
            "population_profitability_claim": "unsupported",
            "interpretation": (
                "descriptive synthetic held-out evaluation grouped by independent board family; "
                "does not support population or real-world profitability claims"
                if is_v2 else
                "descriptive bounded synthetic evaluation; four contexts cannot support a population or real-world profitability claim"
            ),
        },
        "context_manifest": contexts,
        "coverage_preflight": [
            {"context_id": row["context_id"], "split": row["split"], **coverage,
             "coverage_expectation": row.get("coverage_expectation", "positive"),
             "realized_intervention_coverage": "NOT_EXECUTED"}
            for row, coverage in coverages
        ],
        "outcomes_inspected_before_freeze": False,
        "execution_status": "NOT EXECUTED",
    }


if __name__ == "__main__":
    OUTPUT.write_text(json.dumps(build_protocol(), indent=2, sort_keys=True) + "\n",
                      encoding="utf-8")
