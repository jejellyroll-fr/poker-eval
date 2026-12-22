"""Verify native A–D blocker certificates against exhaustive Python traversal."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import solver_profile_rows as rows_export
from fixed_opponent_profile_eval import (
    compose_one_seat_policy,
    exhaustive_pair_best_response_values,
    exhaustive_pair_policy_values,
)
from solver_blocker_ablation import build_four_arms, load_declared_fixture
from solver_profiles import canonical_profile_hash


def _number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{label} must be a finite number")
    try:
        result = float(value)
    except OverflowError as error:
        raise ValueError(f"{label} must be finite") from error
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def _integer(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{label} must be an integer")
    return value


def _integer_vector(value: Any, label: str, expected_len: int) -> list[int]:
    if not isinstance(value, list) or len(value) != expected_len:
        raise ValueError(f"{label} must contain exactly {expected_len} integers")
    return [_integer(item, f"{label}[{index}]") for index, item in enumerate(value)]


def _close(actual: Any, expected: float, label: str) -> None:
    observed = _number(actual, label)
    expected = _number(expected, f"expected {label}")
    tolerance = 1e-10 + 1e-12 * max(abs(observed), abs(expected))
    if abs(observed - expected) > tolerance:
        raise ValueError(f"{label} disagrees with independent calculation")


def _vector(document: Any, label: str, expected_len: int = 2) -> list[float]:
    if not isinstance(document, list) or len(document) != expected_len:
        raise ValueError(f"{label} must contain exactly {expected_len} player values")
    return [_number(value, f"{label}[{index}]") for index, value in enumerate(document)]


def _unit_values(certificate: dict[str, Any], key: str, chips: list[float],
                 big_blind: float) -> None:
    units = certificate.get(key)
    if not isinstance(units, dict):
        raise TypeError(f"{key} must be a unit object")
    if key in ("policy_value", "br_value", "br_gap"):
        _values = _vector(units.get("chips"), f"{key}.chips")
        bb = _vector(units.get("bb"), f"{key}.bb")
        mbb = _vector(units.get("mbb_per_game"), f"{key}.mbb_per_game")
        if len(chips) != 2:
            raise ValueError(f"{key} chips vector must have two players")
        for seat in range(2):
            _close(_values[seat], chips[seat], f"{key}.chips[{seat}]")
            _close(bb[seat], chips[seat] / big_blind, f"{key}.bb[{seat}]")
            _close(mbb[seat], chips[seat] / big_blind * 1000.0,
                   f"{key}.mbb_per_game[{seat}]")
    else:
        for unit, divisor, multiplier in (("chips", 1.0, 1.0),
                                          ("bb", big_blind, 1.0),
                                          ("mbb_per_game", big_blind, 1000.0)):
            _close(units.get(unit), chips[0] / divisor * multiplier,
                   f"{key}.{unit}")


def _validate_certificate(
    cert: Any,
    *,
    label: str,
    seat: int,
    composed: dict[str, Any],
    manifest: dict[str, Any],
    ranges: tuple[str, str],
    policy_values: list[float],
    br_values: list[float],
) -> None:
    if not isinstance(cert, dict):
        raise TypeError(f"{label} seat {seat}: certificate must be an object")
    required = {
        "schema", "generated_by", "issue", "tree_hash", "strategy_hash", "range_hashes",
        "board", "game_scope", "mode", "guarantee", "verdict", "reason", "converged",
        "averaging", "quantization", "combo_width", "combos", "br_iterations",
        "policy_value", "br_value", "br_gap", "nashconv", "exploitability",
        "normalization", "exactness_scope", "input",
    }
    missing = required - set(cert)
    if missing:
        raise ValueError(f"{label} seat {seat}: missing certificate fields {sorted(missing)}")
    expected_scope = cert["game_scope"]
    if (cert["schema"] != "pe-plo4-tree-certification/v1" or
            cert["generated_by"] != "pe-plo4-certify" or
            _integer(cert["issue"], "issue") != 632):
        raise ValueError(f"{label} seat {seat}: unsupported certificate schema or producer")
    if not isinstance(expected_scope, str) or "heads-up PLO4 river" not in expected_scope:
        raise ValueError(f"{label} seat {seat}: unsupported game/variant/public context")
    if cert["mode"] != "exact" or cert["guarantee"] != "nash":
        raise ValueError(f"{label} seat {seat}: unsupported evaluation mode or guarantee")
    if cert["verdict"] != "certified" or cert["reason"] != "none":
        raise ValueError(f"{label} seat {seat}: certificate verdict is not certified")
    if cert["converged"] is not True:
        raise ValueError(f"{label} seat {seat}: certificate is not converged")
    if cert["averaging"] != composed.get("averaging") or cert["averaging"] not in {
        "average_policy", "declared"
    }:
        raise ValueError(f"{label} seat {seat}: policy revision/averaging semantics mismatch")
    if cert["quantization"] != "float64":
        raise ValueError(f"{label} seat {seat}: unsupported numeric encoding")

    if cert["strategy_hash"] != canonical_profile_hash(composed):
        raise ValueError(f"{label} seat {seat}: certificate strategy hash mismatch")
    if cert["tree_hash"] != manifest.get("tree_hash"):
        raise ValueError(f"{label} seat {seat}: certificate tree hash mismatch")
    if cert["range_hashes"] != composed.get("range_hashes"):
        raise ValueError(f"{label} seat {seat}: certificate ordered range hashes mismatch")

    board_cards = rows_export._board_cards_from_text(manifest["board"])
    cert_board = cert["board"]
    if not isinstance(cert_board, str):
        raise TypeError(f"{label} seat {seat}: board must be a string")
    parsed_board = rows_export._board_cards_from_text(cert_board)
    if len(parsed_board) != 5 or set(parsed_board) != set(board_cards):
        raise ValueError(f"{label} seat {seat}: board/public context mismatch")

    width = _integer(cert["combo_width"], "combo_width")
    parsed_ranges = [rows_export.parse_weighted_range(ranges[index], f"range{index}")
                     for index in (0, 1)]
    board_mask = rows_export._board_mask(board_cards)
    live = [sum(1 for combo in row if not combo["mask"] & board_mask)
            for row in parsed_ranges]
    declared = [len(row) for row in parsed_ranges]
    joint_mass = sum(
        left["weight"] * right["weight"]
        for left in parsed_ranges[0] for right in parsed_ranges[1]
        if not ((left["mask"] | right["mask"]) & board_mask)
        and not (left["mask"] & right["mask"])
    )
    combos = cert["combos"]
    if not isinstance(combos, dict):
        raise TypeError(f"{label} seat {seat}: combos must be an object")
    cert_declared = _integer_vector(combos.get("declared"), "combos.declared", 2)
    cert_live = _integer_vector(combos.get("live"), "combos.live", 2)
    if cert_declared != declared or cert_live != live:
        raise ValueError(f"{label} seat {seat}: combo counts disagree with ordered ranges")
    if _integer(combos.get("width"), "combos.width") != width or width != 4:
        raise ValueError(f"{label} seat {seat}: invalid combo width")
    _close(combos.get("joint_mass"), joint_mass, f"{label} seat {seat} joint range mass")

    iterations = cert["br_iterations"]
    if (not isinstance(iterations, list) or len(iterations) != 2 or
            any(_integer(value, "br_iterations") <= 0 for value in iterations)):
        raise ValueError(f"{label} seat {seat}: invalid player count/BR iteration vector")
    exactness = cert["exactness_scope"]
    if not isinstance(exactness, dict) or (
        exactness.get("kind") != "exact_exhaustive_declared_tree_and_legal_deals" or
        exactness.get("br_mode") != "exact_best_response" or
        exactness.get("all_legal_deviations") is not True or
        exactness.get("zero_reach_rows_required") is not True
    ):
        raise ValueError(f"{label} seat {seat}: exactness scope is unsupported")
    cost = exactness.get("certification_cost")
    if not isinstance(cost, dict):
        raise TypeError(f"{label} seat {seat}: certification cost must be an object")
    if _integer_vector(cost.get("br_iterations"), "certification_cost.br_iterations", 2) != iterations:
        raise ValueError(f"{label} seat {seat}: exactness cost/iteration mismatch")
    if (_integer(cost.get("decision_nodes"), "certification_cost.decision_nodes") !=
            manifest["tree_nodes"]["decisions"] or
            _integer(cost.get("terminal_nodes"), "certification_cost.terminal_nodes") !=
            manifest["tree_nodes"]["terminals"] or
            _integer(cost.get("combo_width"), "certification_cost.combo_width") != width):
        raise ValueError(f"{label} seat {seat}: exactness tree dimensions mismatch")

    input_info = cert["input"]
    if not isinstance(input_info, dict):
        raise TypeError(f"{label} seat {seat}: input provenance must be an object")
    if (Path(str(input_info.get("tree_manifest", ""))).name !=
            "plo4-solver-two-raise-1-tree-manifest.json" or
            Path(str(input_info.get("frozen_strategy", ""))).name !=
            f"blocker-{label}-hero-{seat}.json"):
        raise ValueError(f"{label} seat {seat}: input provenance mismatch")
    max_iterations = _integer(input_info.get("max_iterations"), "input.max_iterations")
    if max(iterations) > max_iterations:
        raise ValueError(f"{label} seat {seat}: BR iterations exceed solver configuration")

    big_blind = _number(manifest.get("big_blind"), "manifest.big_blind")
    pot = _number(manifest.get("pot"), "manifest.pot")
    invested = _vector(manifest.get("invested"), "manifest.invested")
    if big_blind <= 0 or pot <= 0:
        raise ValueError(f"{label} seat {seat}: invalid unit normalization")
    rake = manifest.get("rake")
    if not isinstance(rake, dict):
        raise TypeError(f"{label} seat {seat}: rake configuration is missing")
    rake_fraction = _number(rake.get("fraction"), "manifest.rake.fraction")
    rake_cap = _number(rake.get("cap"), "manifest.rake.cap")
    if not (0 <= rake_fraction <= 1 and rake_cap >= 0):
        raise ValueError(f"{label} seat {seat}: invalid rake configuration")
    if rake_fraction != 0.0 or rake_cap != 0.0:
        raise ValueError(
            f"{label} seat {seat}: payoff conservation is unsupported because this certificate "
            "schema does not report independently verifiable realized rake"
        )

    policy = _vector(cert["policy_value"].get("chips") if isinstance(cert["policy_value"], dict)
                     else None, "policy_value.chips")
    br = _vector(cert["br_value"].get("chips") if isinstance(cert["br_value"], dict)
                 else None, "br_value.chips")
    _unit_values(cert, "policy_value", policy_values, big_blind)
    _unit_values(cert, "br_value", br_values, big_blind)
    gap = _vector(cert["br_gap"].get("chips") if isinstance(cert["br_gap"], dict)
                  else None, "br_gap.chips")
    expected_gap = [br[index] - policy[index] for index in range(2)]
    for player in range(2):
        _close(gap[player], expected_gap[player], f"br_gap player {player}")
        _close(gap[player], br_values[player] - policy_values[player],
               f"independent BR gap player {player}")
        if gap[player] < -(1e-10 + 1e-12 * max(abs(br[player]), abs(policy[player]))):
            raise ValueError(f"{label} seat {seat}: negative exact BR gap")
    _unit_values(cert, "br_gap", expected_gap, big_blind)

    nashconv = _number(cert["nashconv"].get("chips") if isinstance(cert["nashconv"], dict)
                       else None, "nashconv.chips")
    expected_nashconv = sum(expected_gap)
    _close(nashconv, expected_nashconv, "NashConv")
    _unit_values(cert, "nashconv", [expected_nashconv], big_blind)
    exploitability = _number(
        cert["exploitability"].get("chips") if isinstance(cert["exploitability"], dict)
        else None, "exploitability.chips"
    )
    expected_exploitability = expected_nashconv / 2.0
    _close(exploitability, expected_exploitability, "exploitability")
    _unit_values(cert, "exploitability", [expected_exploitability], big_blind)
    _close(cert["exploitability"].get("percent_of_reference_pot"),
           expected_exploitability / pot * 100.0, "exploitability percent of pot")

    normalization = cert["normalization"]
    if not isinstance(normalization, dict):
        raise TypeError(f"{label} seat {seat}: normalization must be an object")
    if (normalization.get("unit") != "chips per hand under the declared joint range prior" or
            normalization.get("nashconv") != "unilateral gap 0 + unilateral gap 1" or
            normalization.get("exploitability") != "NashConv / 2 for two-player zero-sum"):
        raise ValueError(f"{label} seat {seat}: unsupported value normalization")
    reference_pot = _number(normalization.get("initial_pot_reference"),
                            "normalization.initial_pot_reference")
    _close(reference_pot, pot, "reference pot")
    _close(sum(policy), pot + sum(invested), "constant-sum payoff conservation")


def verify(root: Path) -> dict[str, Any]:
    target, rows, manifest, ranges = load_declared_fixture(root)
    result_dir = root / "research/strategy_generalization/results/fixed-opponent-plo4-v1"
    arms_by_seat = {
        seat: build_four_arms(target, rows, manifest, ranges,
                              profile_id="plo4-solver-two-raise-1", seat=seat)[0]
        for seat in (0, 1)
    }
    rows_out = []
    for seat in (0, 1):
        for label, arm_id in zip("ABCD", (
            "frozen_solver_reference", "blocker_blind_category_heuristic",
            "nuts_blocker_only_heuristic", "full_conditional_combo_heuristic",
        ), strict=True):
            composed = (target if label == "A" else
                        compose_one_seat_policy(target, arms_by_seat[seat][arm_id], seat))
            cert = json.loads((result_dir / f"native-blocker-{label}-hero-{seat}.json").read_text())
            values = exhaustive_pair_policy_values(manifest, composed, ranges)
            br_values = exhaustive_pair_best_response_values(manifest, composed, ranges)
            _validate_certificate(
                cert, label=label, seat=seat, composed=composed, manifest=manifest,
                ranges=ranges, policy_values=values, br_values=br_values,
            )
            rows_out.append({
                "arm": label, "hero_seat": seat,
                "strategy_hash": cert["strategy_hash"],
                "verdict": cert["verdict"], "mode": cert["mode"],
                "root_values_chips": cert["policy_value"]["chips"],
                "best_response_values_chips": cert["br_value"]["chips"],
                "nashconv_chips": cert["nashconv"]["chips"],
                "exhaustive_root_values_chips": values,
                "exhaustive_best_response_values_chips": br_values,
                "max_abs_agreement_delta_chips": max(
                    *[abs(float(cert["policy_value"]["chips"][s]) - values[s]) for s in (0, 1)],
                    *[abs(float(cert["br_value"]["chips"][s]) - br_values[s]) for s in (0, 1)],
                ),
            })
    return {"schema": "pe-native-blocker-ablation-certification/v1", "rows": rows_out}


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    output = verify(root)
    path = root / "research/strategy_generalization/results/fixed-opponent-plo4-v1/native-blocker-ablation-certification-v1.json"
    path.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")
