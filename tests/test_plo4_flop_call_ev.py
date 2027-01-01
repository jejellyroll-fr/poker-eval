#!/usr/bin/env python3
"""Issue 659 integration test: independent oracle and versioned fixture.

Usage:
    python3 tests/test_plo4_flop_call_ev.py <pe-plo4-flop-call-ev> <fixture> <sha256>
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_oracle():
    path = ROOT / "research" / "plo4_flop_call_ev" / "oracle.py"
    spec = importlib.util.spec_from_file_location("plo4_flop_call_ev_oracle", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def cli_number(text) -> str:
    """The CLI reads decimals; fixture rationals use p/q strings."""
    value = str(text)
    if "/" in value:
        return format(float(Fraction(value)), ".17g")
    return value


def cli_arguments(scenario: dict) -> list[str]:
    data = scenario["input"]
    args = [
        "--board", data["board"],
        "--live", str(data["live_seat_count"]),
        "--actor", str(data["actor"]),
        "--folded", "1" if data["has_folded_seat"] else "0",
        "--pot", str(data["pot"]),
        "--contributions", ",".join(str(value) for value in data["contributions"]),
        "--big-blind", str(data.get("big_blind", "1")),
        "--rake-fraction", cli_number(scenario["rake"]["fraction"]),
        "--rake-cap", cli_number(scenario["rake"]["cap"]),
        "--legal-actions", ",".join(data["legal_actions"]),
        "--conditioning", data["conditioning"],
        "--payoff", data["payoff"],
        "--further-action", str(data["further_action"]),
    ]
    if data.get("dead"):
        args += ["--dead", data["dead"]]
    if data.get("input_mode") == "joint_deals":
        args += ["--input-mode", "joint_deals"]
        for joint in scenario["joint_deals"]:
            hands = list(joint["live"])
            if data["has_folded_seat"]:
                hands.append(joint["folded"])
            args += [
                "--joint-deal",
                "|".join(hands) + ":" + cli_number(joint["weight"]),
            ]
    else:
        holdings = scenario["conditional_holdings"]
        weights = scenario["weights"]
        for seat, seat_holdings in enumerate(holdings["live"]):
            entries = []
            for combo_index, hand in enumerate(seat_holdings):
                weight = cli_number(weights["live"][seat][combo_index])
                entries.append(f"{hand}:{weight}")
            args += ["--range", ",".join(entries)]
        if data["has_folded_seat"]:
            entries = []
            for index, hand in enumerate(holdings["folded"]):
                entries.append(f"{hand}:{cli_number(weights['folded'][index])}")
            args += ["--range", ",".join(entries)]
    return args


def run_cli(tool: Path, scenario: dict) -> tuple[int, dict]:
    result = subprocess.run(
        [str(tool), *cli_arguments(scenario)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise AssertionError(
            f"{scenario['id']}: invalid JSON output ({error}):\n"
            f"stdout={result.stdout}\nstderr={result.stderr}"
        ) from error
    return result.returncode, payload


def check_close(label: str, got: float, want: Fraction) -> None:
    if not math.isfinite(got):
        raise AssertionError(f"{label}: non-finite value {got}")
    if abs(got - float(want)) > 1e-12:
        raise AssertionError(f"{label}: got {got}, expected {float(want)} ({want})")


def check_expected(scenario: dict, oracle_result: dict) -> None:
    expected = scenario.get("expected", {})
    direct = (
        "compatible_mass",
        "legal_joint_deals",
        "boards_per_deal",
        "boards_enumerated",
        "actor_equity",
        "seat_equity",
        "call_price",
        "gross_pot_after_call",
        "rake_applied",
        "net_pot_after_call",
        "break_even_equity",
        "call_ev_chips",
        "call_ev_bb",
    )
    for key in direct:
        if key not in expected:
            continue
        want = expected[key]
        got = oracle_result[key]
        if isinstance(want, list):
            if list(got) != list(want):
                raise AssertionError(
                    f"{scenario['id']}: oracle {key} {got} != golden {want}"
                )
        elif str(got) != str(want):
            raise AssertionError(
                f"{scenario['id']}: oracle {key} {got} != golden {want}"
            )
    if "per_deal_outcome_counts" in expected:
        got = oracle_result["per_deal"][0]["outcome_counts"]
        if got != expected["per_deal_outcome_counts"]:
            raise AssertionError(
                f"{scenario['id']}: per-deal counts {got} != golden "
                f"{expected['per_deal_outcome_counts']}"
            )


def check_cli_result(scenario: dict, payload: dict, oracle_result: dict) -> None:
    label = scenario["id"]
    checks = {
        "schema": "pe-plo4-flop-call-ev/v1",
        "evidence_kind": "local_flop_call_ev_reference",
        "status": "ok",
    }
    for key, want in checks.items():
        if payload.get(key) != want:
            raise AssertionError(
                f"{label}: {key} is {payload.get(key)!r}, expected {want!r}"
            )
    for key in ("strategy_certification", "exploitability", "solve_time"):
        if payload.get(key) is not None:
            raise AssertionError(f"{label}: {key} must stay separate and null")
    local = payload.get("local_result")
    if not isinstance(local, dict):
        raise AssertionError(f"{label}: local_result missing")
    check_close(f"{label} compatible_mass", float(local["compatible_mass"]),
                Fraction(oracle_result["compatible_mass"]))
    for key in ("legal_joint_deals", "boards_per_deal", "boards_enumerated"):
        if int(local[key]) != int(oracle_result[key]):
            raise AssertionError(f"{label}: {key} {local[key]} != {oracle_result[key]}")
    for key in (
        "actor_equity",
        "call_price",
        "gross_pot_after_call",
        "rake_applied",
        "net_pot_after_call",
        "break_even_equity",
        "call_ev_chips",
        "call_ev_bb",
    ):
        check_close(f"{label} {key}", float(local[key]), Fraction(oracle_result[key]))
    if local["coverage"]["complete"] is not True:
        raise AssertionError(f"{label}: coverage is incomplete")
    actions = local["legal_actions"]
    if sorted(actions) != ["call", "fold"]:
        raise AssertionError(f"{label}: recorded legal actions {actions}")
    ev_by_action = local["conditional_action_ev_bb"]
    check_close(f"{label} fold EV", float(ev_by_action["fold"]), Fraction(0))
    check_close(f"{label} call EV", float(ev_by_action["call"]),
                Fraction(oracle_result["call_ev_bb"]))
    for seat, want in enumerate(oracle_result["seat_equity"]):
        check_close(f"{label} seat {seat}", float(local["seat_equity"][seat]),
                    Fraction(want))
    total = sum(Fraction(value) for value in oracle_result["seat_equity"])
    if total != 1:
        raise AssertionError(f"{label}: seat equity conservation {total} != 1")
    if len(local["per_deal"]) != len(oracle_result["per_deal"]):
        raise AssertionError(f"{label}: per-deal count differs")
    for index, (got, want) in enumerate(
        zip(local["per_deal"], oracle_result["per_deal"])
    ):
        if got["outcome_counts"] != want["outcome_counts"]:
            raise AssertionError(
                f"{label}: deal {index} counts {got['outcome_counts']} != "
                f"{want['outcome_counts']}"
            )
        check_close(f"{label} deal {index} weight", float(got["weight"]),
                    Fraction(want["weight"]))
        if got["boards"] != want["boards"]:
            raise AssertionError(f"{label}: deal {index} boards differ")
        if got["folded_cards"] != want["folded_cards"]:
            raise AssertionError(
                f"{label}: deal {index} folded cards {got['folded_cards']} != "
                f"{want['folded_cards']}"
            )


def folded_marginals(scenario: dict) -> dict[str, Fraction]:
    holdings = scenario["conditional_holdings"]["folded"]
    weights = scenario["weights"]["folded"]
    result: dict[str, Fraction] = {}
    for hand, weight in zip(holdings, weights):
        compact = hand.replace(" ", "")
        cards = [compact[i : i + 2] for i in range(0, len(compact), 2)]
        for card in cards:
            result[card] = result.get(card, Fraction(0)) + Fraction(weight)
    return {card: value for card, value in result.items() if value != 0}


def main() -> int:
    if len(sys.argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    tool = Path(sys.argv[1])
    fixture_path = Path(sys.argv[2])
    digest_path = Path(sys.argv[3])
    fixture_bytes = fixture_path.read_bytes()
    digest_line = digest_path.read_text(encoding="utf-8").strip().split()
    actual_digest = hashlib.sha256(fixture_bytes).hexdigest()
    if digest_line[0] != actual_digest:
        raise AssertionError(
            f"fixture digest mismatch: {digest_line[0]} != {actual_digest}"
        )
    if len(digest_line) > 1 and digest_line[1] != fixture_path.name:
        raise AssertionError(
            f"fixture digest filename {digest_line[1]!r} != {fixture_path.name!r}"
        )

    fixture = json.loads(fixture_bytes.decode("utf-8"))
    if fixture.get("fixture_id") != "plo4_flop_call_ev_v1":
        raise AssertionError("unexpected fixture id")
    oracle = load_oracle()
    results = oracle.run_fixture(fixture)
    scenarios = {scenario["id"]: scenario for scenario in fixture["scenarios"]}

    for scenario_id, oracle_result in results.items():
        scenario = scenarios[scenario_id]
        check_expected(scenario, oracle_result)
        returncode, payload = run_cli(tool, scenario)
        if returncode != 0:
            raise AssertionError(
                f"{scenario_id}: CLI exit {returncode}: {payload}"
            )
        check_cli_result(scenario, payload, oracle_result)

    for scenario_id, scenario in scenarios.items():
        expected_status = scenario.get("expected", {}).get("status", "ok")
        if expected_status == "ok":
            continue
        returncode, payload = run_cli(tool, scenario)
        if returncode != 2:
            raise AssertionError(
                f"{scenario_id}: rejection exit {returncode}, expected 2"
            )
        if payload.get("status") != expected_status:
            raise AssertionError(
                f"{scenario_id}: rejection status {payload.get('status')!r} != "
                f"{expected_status!r}"
            )
        if payload.get("local_result") is not None:
            raise AssertionError(f"{scenario_id}: rejected request produced a result")

    row1 = scenarios["folded_bb_row1"]
    row2 = scenarios["folded_bb_row2"]
    if folded_marginals(row1) != folded_marginals(row2):
        raise AssertionError("rows 1 and 2 must share the same per-card marginals")
    row1_ev = Fraction(results["folded_bb_row1"]["call_ev_bb"])
    row2_ev = Fraction(results["folded_bb_row2"]["call_ev_bb"])
    if not (row1_ev == Fraction(-29, 333) and row2_ev == Fraction(338, 1665)):
        raise AssertionError("folded rows do not match the issue goldens")
    if row1_ev >= 0 or row2_ev <= 0:
        raise AssertionError("the two folded rows must straddle indifference")

    three = results["three_live_bb_call"]
    if three["per_deal"][0]["outcome_counts"] != [0, 35, 559, 0, 26, 46, 0, 0]:
        raise AssertionError("three-live outcome counts do not match the issue")
    if Fraction(three["actor_equity"]) != Fraction(29, 333):
        raise AssertionError("three-live BTN share is not 29/333")
    two = results["two_live_unfolded_control"]
    if two["boards_per_deal"] != 820:
        raise AssertionError("two-live control does not have 820 boards")
    if two["per_deal"][0]["outcome_counts"][1] != 131:
        raise AssertionError("two-live control win count is not 131")
    if two["per_deal"][0]["outcome_counts"][3] != 0:
        raise AssertionError("two-live control must have 0 ties")

    print(
        "test_plo4_flop_call_ev: independent oracle, fixture digest and "
        f"{len(results)} exact scenarios agree with the CLI"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
