from __future__ import annotations

import math
import random
import sys
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

import fixed_opponent_ev as ev

TREE = {
    "schema": "pe-fixed-opponent-tree/v1",
    "root": "deal",
    "nodes": [
        {"id": "deal", "kind": "chance", "outcomes": [
            {"probability": 0.25, "child": "hero"},
            {"probability": 0.75, "child": "hero"},
        ]},
        {"id": "hero", "kind": "decision", "player": 0, "actions": [
            {"id": "check", "child": "villain"},
            {"id": "bet", "child": "bet_terminal"},
        ]},
        {"id": "villain", "kind": "decision", "player": 1, "actions": [
            {"id": "fold", "child": "fold_terminal"},
            {"id": "call", "child": "call_terminal"},
        ]},
        {"id": "bet_terminal", "kind": "terminal", "utility": [2, -2]},
        {"id": "fold_terminal", "kind": "terminal", "utility": [1, -1]},
        {"id": "call_terminal", "kind": "terminal", "utility": [-4, 4]},
    ],
}


def exhaustive_oracle(tree, policies):
    """Independent path-product oracle, intentionally separate from recursion."""
    nodes = {node["id"]: node for node in tree["nodes"]}
    terminal_mass = {node_id: 0.0 for node_id, node in nodes.items()
                     if node["kind"] == "terminal"}

    def paths(node_id, mass):
        node = nodes[node_id]
        if node["kind"] == "terminal":
            terminal_mass[node_id] += mass
            return
        if node["kind"] == "chance":
            branches = [(outcome["child"], outcome["probability"])
                        for outcome in node["outcomes"]]
        else:
            probabilities = policies[node["player"]][node_id]
            branches = [(action["child"], probabilities[index])
                        for index, action in enumerate(node["actions"])]
        for child, branch_probability in branches:
            paths(child, mass * branch_probability)

    paths(tree["root"], 1.0)
    utility = [0.0, 0.0]
    for terminal_id, mass in terminal_mass.items():
        for seat in (0, 1):
            utility[seat] += mass * nodes[terminal_id]["utility"][seat]
    return tuple(utility), terminal_mass


def test_policy_dependent_reach_matches_exhaustive_oracle():
    opponent = {"villain": [0.6, 0.4]}
    candidates = {
        "reference": {"hero": [0.25, 0.75]},
        "target_fit": {"hero": [0.8, 0.2]},
        "identity_transfer": {"hero": [0.5, 0.5]},
        "transfer": {"hero": [0.9, 0.1]},
    }
    report = ev.fixed_opponent_comparison(TREE, 0, opponent, candidates)
    for name, hero in candidates.items():
        policies = {0: hero, 1: opponent}
        expected, terminal_mass = exhaustive_oracle(TREE, policies)
        actual = ev.evaluate_complete_profile(TREE, policies)
        assert all(math.isclose(left, right, rel_tol=0.0, abs_tol=1e-12)
                   for left, right in zip(actual.root_values, expected, strict=True))
        for terminal, mass in terminal_mass.items():
            assert math.isclose(actual.terminal_probability[terminal], mass,
                                rel_tol=0.0, abs_tol=1e-15)
        assert math.isclose(report["root_ev_chips"][name], expected[0])
    assert report["opponent_policy_is_fixed"] is True
    assert report["nashconv_or_local_regret_included"] is False
    loss = report["signed_decomposition_chips"]
    assert math.isclose(loss["simplification_loss_chips"] + loss["additional_transfer_loss_chips"],
                        loss["total_loss_chips"], rel_tol=0.0, abs_tol=1e-14)
    # Reach at the opponent node changes as the target policy changes.
    reaches = report["policy_dependent_reach_probability"]
    assert reaches["reference"]["villain"] != reaches["target_fit"]["villain"]


def test_incomplete_policy_is_rejected_instead_of_using_exported_reach():
    try:
        ev.evaluate_complete_profile(TREE, {0: {}, 1: {"villain": [1, 0]}})
    except ev.FixedOpponentEVError as error:
        assert "seat 0 policy must cover" in str(error)
    else:
        raise AssertionError("incomplete policy unexpectedly evaluated")


def test_signed_losses_may_be_negative():
    candidates = {
        "reference": {"hero": [1.0, 0.0]},
        "target_fit": {"hero": [0.5, 0.5]},
        "transfer": {"hero": [0.0, 1.0]},
    }
    result = ev.fixed_opponent_comparison(
        TREE, 0, {"villain": [1.0, 0.0]}, candidates
    )
    assert result["signed_decomposition_chips"]["total_loss_chips"] < 0.0


def test_decomposition_tolerance_scales_with_ev_magnitudes():
    # Subtraction at these scales accumulates ordinary IEEE-754 rounding.
    for reference, target_fit, transfer in (
        (10000.0, 0.1, 20000.0),
        (1.0, 1000000.0, 0.1),
        (-1000000.0, -0.1, 1000000.0),
    ):
        local_tree = {
            "schema": "pe-fixed-opponent-tree/v1", "root": "r", "nodes": [
                {"id": "r", "kind": "decision", "player": 0, "actions": [
                    {"id": "a", "child": "a"}, {"id": "b", "child": "b"},
                    {"id": "c", "child": "c"}]},
                {"id": "a", "kind": "terminal", "utility": [reference, -reference]},
                {"id": "b", "kind": "terminal", "utility": [target_fit, -target_fit]},
                {"id": "c", "kind": "terminal", "utility": [transfer, -transfer]},
            ]}
        candidates = {
            "reference": {"r": [1, 0, 0]},
            "target_fit": {"r": [0, 1, 0]},
            "transfer": {"r": [0, 0, 1]},
        }
        report = ev.fixed_opponent_comparison(local_tree, 0, {}, candidates)
        assert report["signed_decomposition_chips"] is not None


def test_shared_dag_is_evaluated_linearly_and_reach_is_aggregated():
    nodes = [{"id": "n0", "kind": "chance", "outcomes": [
        {"probability": 0.5, "child": "n1"},
        {"probability": 0.5, "child": "n1"},
    ]}]
    for index in range(1, 35):
        nodes.append({"id": f"n{index}", "kind": "chance", "outcomes": [
            {"probability": 0.5, "child": f"n{index + 1}"},
            {"probability": 0.5, "child": f"n{index + 1}"},
        ]})
    nodes.append({"id": "n35", "kind": "terminal", "utility": [7.0, -7.0]})
    tree = {"schema": "pe-fixed-opponent-tree/v1", "root": "n0", "nodes": nodes}
    result = ev.evaluate_complete_profile(tree, {0: {}, 1: {}})
    assert result.root_values == (7.0, -7.0)
    assert result.reach_probability["n35"] == 1.0
    assert result.terminal_probability["n35"] == 1.0


def test_malformed_references_cycles_and_nonfinite_utilities_raise_domain_error():
    malformed = [
        {"schema": "pe-fixed-opponent-tree/v1", "root": [], "nodes": []},
        {"schema": "pe-fixed-opponent-tree/v1", "root": "r", "nodes": [
            {"id": "r", "kind": "chance", "outcomes": [None]}]},
        {"schema": "pe-fixed-opponent-tree/v1", "root": "r", "nodes": [
            {"id": "r", "kind": "decision", "player": 0,
             "actions": [{"id": "x", "child": []}]}]},
        {"schema": "pe-fixed-opponent-tree/v1", "root": "r", "nodes": [
            {"id": "r", "kind": "chance", "outcomes": [{"probability": 1, "child": "r"}]}]},
        {"schema": "pe-fixed-opponent-tree/v1", "root": "r", "nodes": [
            {"id": "r", "kind": "terminal", "utility": [float("nan"), 0]}]},
    ]
    for tree in malformed:
        try:
            ev.validate_tree(tree)
        except ev.FixedOpponentEVError:
            pass
        else:
            raise AssertionError("malformed tree unexpectedly validated")



def _abc_tree(utilities):
    return {"schema": "pe-fixed-opponent-tree/v1", "root": "r", "nodes": [
        {"id": "r", "kind": "decision", "player": 0, "actions": [
            {"id": name, "child": name} for name in "abc"]},
        *[{"id": name, "kind": "terminal", "utility": [value, -value]}
          for name, value in zip("abc", utilities, strict=True)],
    ]}


def _rejects(call):
    try:
        call()
    except ev.FixedOpponentEVError:
        return
    raise AssertionError("invalid input was not rejected with a domain error")


def test_integers_too_large_for_a_float_are_domain_errors():
    _rejects(lambda: ev.validate_tree(_abc_tree([10 ** 400, 0, 0])))
    _rejects(lambda: ev.evaluate_complete_profile(
        _abc_tree([1, 2, 3]), {0: {"r": [10 ** 400, 0, 0]}, 1: {}}))


def test_seats_must_be_integers():
    _rejects(lambda: ev.fixed_opponent_comparison(
        _abc_tree([1, 2, 3]), 1.0, {"r": [1, 0, 0]}, {"x": {}}))
    tree = _abc_tree([1, 2, 3])
    tree["nodes"][0]["player"] = 1.0
    _rejects(lambda: ev.validate_tree(tree))


def test_overflowing_expected_values_are_domain_errors():
    largest = sys.float_info.max
    # The row is normalized within tolerance, yet the weighted sum overflows.
    _rejects(lambda: ev.evaluate_complete_profile(
        _abc_tree([largest, largest, 0]),
        {0: {"r": [0.5, 0.5000000000004, 0]}, 1: {}}))
    # Every root EV is finite, but their differences are not.
    _rejects(lambda: ev.fixed_opponent_comparison(
        _abc_tree([largest, 0, -largest]), 0, {},
        {"reference": {"r": [1, 0, 0]}, "target_fit": {"r": [0, 1, 0]},
         "transfer": {"r": [0, 0, 1]}}))


def test_nodes_unreachable_from_the_root_are_rejected():
    tree = _abc_tree([1, 2, 3])
    tree["nodes"].append({"id": "orphan", "kind": "terminal", "utility": [9, 9]})
    _rejects(lambda: ev.validate_tree(tree))


def _random_row(rng, size):
    cuts = sorted(rng.randint(0, 16) for _ in range(size - 1))
    return [(high - low) / 16 for low, high in zip([0, *cuts], [*cuts, 16], strict=True)]


def _random_game(rng):
    """A random DAG with distinct children, raked payoffs and both seats."""
    nodes = [{"id": f"t{index}", "kind": "terminal",
              "utility": [rng.randint(-20, 20), rng.randint(-20, 20)]}
             for index in range(4)]
    available = [node["id"] for node in nodes]
    orphans = list(available)
    policies = {0: {}, 1: {}}
    index = 0
    while len(orphans) > 1 or index < 4:
        size = rng.randint(2, 3)
        children = [orphans.pop(rng.randrange(len(orphans)))
                    for _ in range(min(size, len(orphans)))]
        children += rng.sample([name for name in available if name not in children],
                               size - len(children))
        node_id = f"n{index}"
        if rng.random() < 0.3:
            nodes.append({"id": node_id, "kind": "chance", "outcomes": [
                {"probability": probability, "child": child}
                for probability, child in zip(_random_row(rng, size), children,
                                              strict=True)]})
        else:
            seat = rng.randint(0, 1)
            nodes.append({"id": node_id, "kind": "decision", "player": seat,
                          "actions": [{"id": str(action), "child": child}
                                      for action, child in enumerate(children)]})
            policies[seat][node_id] = _random_row(rng, size)
        available.append(node_id)
        orphans.append(node_id)
        index += 1
    tree = {"schema": "pe-fixed-opponent-tree/v1", "root": orphans[0], "nodes": nodes}
    return tree, policies


def _fraction_oracle(tree, policies):
    """Enumerate every root-to-terminal path in exact rational arithmetic."""
    nodes = {node["id"]: node for node in tree["nodes"]}
    reach = {node_id: Fraction(0) for node_id in nodes}
    value = [Fraction(0), Fraction(0)]

    def walk(node_id, mass):
        node = nodes[node_id]
        reach[node_id] += mass
        if node["kind"] == "terminal":
            for seat in (0, 1):
                value[seat] += mass * node["utility"][seat]
        elif node["kind"] == "chance":
            for outcome in node["outcomes"]:
                walk(outcome["child"], mass * Fraction(outcome["probability"]))
        else:
            row = policies[node["player"]][node_id]
            for action, probability in zip(node["actions"], row, strict=True):
                walk(action["child"], mass * Fraction(probability))

    walk(tree["root"], Fraction(1))
    return value, reach


def test_random_games_match_an_exact_path_enumeration():
    rng = random.Random(701)
    for _ in range(200):
        tree, policies = _random_game(rng)
        value, reach = _fraction_oracle(tree, policies)
        result = ev.evaluate_complete_profile(tree, policies)
        for seat in (0, 1):
            assert math.isclose(result.root_values[seat], float(value[seat]),
                                rel_tol=0.0, abs_tol=1e-9)
            report = ev.fixed_opponent_comparison(
                tree, seat, policies[1 - seat], {"candidate": policies[seat]})
            assert math.isclose(report["root_ev_chips"]["candidate"],
                                float(value[seat]), rel_tol=0.0, abs_tol=1e-9)
        for node_id, mass in reach.items():
            assert math.isclose(result.reach_probability[node_id], float(mass),
                                rel_tol=0.0, abs_tol=1e-12)
