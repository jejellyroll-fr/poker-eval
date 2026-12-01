"""Optional extensive-form cross-check against the Gambit LP solver."""

import json
import math
import os
import shutil
from subprocess import TimeoutExpired, run
from fractions import Fraction

import pyspiel
from open_spiel.python import policy
from open_spiel.python.algorithms import exploitability


COMPARISON_TOLERANCE = 1e-6


def _fraction(value):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("Gambit export values must be finite")
    return Fraction(str(value))


def _fraction_text(value):
    return str(value.numerator) if value.denominator == 1 else str(value)


def _quoted(value):
    return json.dumps(str(value))


def export_gambit_efg(game, max_nodes):
    """Export a bounded perfect-recall two-player zero-sum game as EFG 2."""
    game_type = game.get_type()
    if game.num_players() != 2:
        raise ValueError("Gambit sequence-form export requires exactly two players")
    if game_type.dynamics != pyspiel.GameType.Dynamics.SEQUENTIAL:
        raise ValueError("Gambit sequence-form export requires sequential dynamics")
    if game_type.utility != pyspiel.GameType.Utility.ZERO_SUM:
        raise ValueError("Gambit sequence-form export requires zero-sum utilities")
    if max_nodes <= 0:
        raise ValueError("max_nodes must be positive")

    lines = [
        'EFG 2 R "poker-eval bounded sequence-form reference" '
        '{ "Player 1" "Player 2" }'
    ]
    info_ids = [{}, {}]
    info_records = [{}, {}]
    own_sequences = [(), ()]
    counts = {"nodes": 0, "terminals": 0, "chance_events": 0,
              "zero_probability_chance_outcomes_skipped": 0}

    def walk(state, sequences):
        counts["nodes"] += 1
        if counts["nodes"] > max_nodes:
            raise ValueError("Gambit EFG export node limit exceeded")

        if state.is_terminal():
            returns = state.returns()
            if (len(returns) != 2 or not all(math.isfinite(float(v)) for v in returns)
                    or abs(float(returns[0]) + float(returns[1])) > 1e-10):
                raise ValueError("Gambit EFG export requires finite zero-sum returns")
            counts["terminals"] += 1
            outcome = counts["terminals"]
            payoff_0 = _fraction_text(_fraction(returns[0]))
            payoff_1 = _fraction_text(_fraction(returns[1]))
            lines.append(
                't "" {} "Outcome {}" {{ {} {} }}'.format(
                    outcome, outcome, payoff_0, payoff_1))
            return

        if state.is_chance_node():
            outcomes = [(int(action), float(probability))
                        for action, probability in state.chance_outcomes()]
            total = sum(probability for _, probability in outcomes)
            if (not math.isfinite(total) or abs(total - 1.0) > 1e-10
                    or any(probability < 0.0 or not math.isfinite(probability)
                           for _, probability in outcomes)):
                raise ValueError("invalid chance distribution during Gambit export")
            positive = [(action, _fraction(probability))
                        for action, probability in outcomes if probability > 0.0]
            counts["zero_probability_chance_outcomes_skipped"] += (
                len(outcomes) - len(positive))
            if not positive:
                raise ValueError("chance node has no positive-probability outcome")
            fraction_total = sum((probability for _, probability in positive),
                                 Fraction(0, 1))
            counts["chance_events"] += 1
            event_id = counts["chance_events"]
            action_probs = " ".join(
                "{} {}".format(_quoted("a{}".format(action)),
                               _fraction_text(probability / fraction_total))
                for action, probability in positive)
            lines.append(
                'c "" {} {} {{ {} }} 0'.format(
                    event_id, _quoted("Chance {}".format(event_id)), action_probs))
            for action, _ in positive:
                walk(state.child(action), sequences)
            return

        player = state.current_player()
        if player not in (0, 1):
            raise ValueError("Gambit EFG export rejects simultaneous or invalid turns")
        info_state = state.information_state_string(player)
        actions = tuple(sorted(int(action) for action in state.legal_actions(player)))
        if not actions:
            raise ValueError("nonterminal information state has no legal actions")
        parent = sequences[player]
        record = info_records[player].get(info_state)
        if record is None:
            info_id = len(info_ids[player]) + 1
            info_ids[player][info_state] = info_id
            info_records[player][info_state] = {
                "parent": parent,
                "actions": actions,
            }
        else:
            info_id = info_ids[player][info_state]
            if record["parent"] != parent or record["actions"] != actions:
                raise ValueError("Gambit EFG export found imperfect recall or inconsistent actions")

        labels = " ".join(_quoted("a{}".format(action)) for action in actions)
        lines.append('p "" {} {} {} {{ {} }} 0'.format(
            player + 1, info_id, _quoted("P{}_I{}".format(player + 1, info_id)), labels))
        for action in actions:
            next_sequences = list(sequences)
            next_sequences[player] = parent + ((info_state, action),)
            walk(state.child(action), tuple(next_sequences))

    walk(game.new_initial_state(), own_sequences)
    return "\n".join(lines) + "\n", info_ids, info_records, counts


def _parse_equilibrium(output, info_records):
    equilibrium_lines = [line.strip() for line in output.splitlines()
                         if line.strip().startswith("NE,")]
    if not equilibrium_lines:
        raise RuntimeError("gambit-lp returned no behavior equilibrium")
    fields = equilibrium_lines[0].split(",")
    try:
        probabilities = [float(value.strip()) for value in fields[1:]]
    except ValueError as error:
        raise RuntimeError("gambit-lp returned a malformed behavior profile") from error
    expected_count = sum(
        len(record["actions"])
        for player_records in info_records
        for record in player_records.values())
    if len(probabilities) != expected_count:
        raise RuntimeError(
            "gambit-lp behavior profile has {} probabilities; expected {}".format(
                len(probabilities), expected_count))

    strategies = [{}, {}]
    offset = 0
    for player in (0, 1):
        for info_state, record in info_records[player].items():
            count = len(record["actions"])
            row = probabilities[offset:offset + count]
            offset += count
            if (not all(math.isfinite(value) and value >= -COMPARISON_TOLERANCE
                        for value in row)
                    or abs(sum(row) - 1.0) > COMPARISON_TOLERANCE):
                raise RuntimeError("gambit-lp returned an invalid behavior distribution")
            row = [max(0.0, value) for value in row]
            total = sum(row)
            strategies[player][info_state] = {
                action: value / total for action, value in zip(record["actions"], row)
            }
    return strategies


class _GambitProfilePolicy(policy.Policy):
    def __init__(self, game, strategies):
        super().__init__(game, [0, 1])
        self.strategies = strategies

    def action_probabilities(self, state, player_id=None):
        player = state.current_player() if player_id is None else player_id
        info_state = state.information_state_string(player)
        try:
            return self.strategies[player][info_state]
        except KeyError as error:
            raise RuntimeError(
                "Gambit profile is missing information state {}".format(info_state)
            ) from error


def cross_check_with_gambit(game, reference_value, max_nodes,
                            timeout_seconds=120, decimal_digits=12,
                            best_response_oracle=None):
    """Solve an exported EFG with Gambit and certify its profile on the source game."""
    if timeout_seconds <= 0 or not math.isfinite(timeout_seconds):
        raise ValueError("Gambit time limit must be finite and positive")
    if not 6 <= decimal_digits <= 16:
        raise ValueError("Gambit decimal precision must be between 6 and 16")
    efg, info_ids, info_records, counts = export_gambit_efg(game, max_nodes)
    executable = shutil.which("gambit-lp")
    if executable is None:
        raise RuntimeError("Gambit executable not found: gambit-lp")
    executable = os.path.realpath(executable)
    try:
        # Fixed solver from PATH, no shell, generated EFG on stdin.
        completed = run(  # nosec B603
            [executable, "-q", "-d", str(decimal_digits)],
            input=efg, text=True, capture_output=True,
            check=False, timeout=timeout_seconds)
    except FileNotFoundError as error:
        raise RuntimeError("Gambit executable not found: gambit-lp") from error
    except TimeoutExpired as error:
        raise RuntimeError("gambit-lp exceeded its time limit") from error
    if completed.returncode != 0:
        raise RuntimeError("gambit-lp failed: " + completed.stderr.strip())

    strategies = _parse_equilibrium(completed.stdout, info_records)
    profile = _GambitProfilePolicy(game, strategies)

    def expected_value(state):
        if state.is_terminal():
            return float(state.returns()[0])
        if state.is_chance_node():
            return sum(float(probability) * expected_value(state.child(action))
                       for action, probability in state.chance_outcomes()
                       if probability > 0.0)
        player = state.current_player()
        probabilities = profile.action_probabilities(state, player)
        return sum(float(probabilities[action]) * expected_value(state.child(action))
                   for action in state.legal_actions(player))

    value = expected_value(game.new_initial_state())
    def sequence_form_best_response_gap():
        if best_response_oracle is None:
            raise RuntimeError(
                "OpenSpiel exact best response failed and no sequence-form fallback was provided")
        best_response_oracle._walk(
            game.new_initial_state(), (0, 0), 1.0)
        e0, b0, _ = best_response_oracle._flow_matrix(0)
        e1, b1, _ = best_response_oracle._flow_matrix(1)

        realization = []
        for player in (0, 1):
            masses = [0.0] * len(best_response_oracle.sequence_keys[player])
            masses[0] = 1.0
            for info_state, record in best_response_oracle.infosets[player].items():
                parent_mass = masses[record["parent"]]
                for action in record["actions"]:
                    sequence_id = best_response_oracle.sequence_ids[player][
                        (info_state, action)]
                    masses[sequence_id] = (
                        parent_mass * strategies[player][info_state][action])
            realization.append(masses)

        return best_response_oracle._sequence_form_original_game_exploitability(
            e0, b0, e1, b1, realization[0], realization[1], value)

    if counts["zero_probability_chance_outcomes_skipped"]:
        br_gap = float(sequence_form_best_response_gap())
        br_method = "independent_sequence_form_best_response"
    else:
        try:
            br_gap = float(exploitability.exploitability(game, profile))
            br_method = "openspiel_exact_best_response"
        except pyspiel.SpielError:
            br_gap = float(sequence_form_best_response_gap())
            br_method = "independent_sequence_form_best_response"
    value_difference = abs(value - float(reference_value))
    if value_difference > COMPARISON_TOLERANCE:
        raise RuntimeError("Gambit equilibrium value differs from the sequence-form oracle")
    if br_gap > COMPARISON_TOLERANCE:
        raise RuntimeError("Gambit equilibrium profile fails independent best-response check")

    return {
        "solver": "gambit-lp",
        "formulation": "Gambit sequence form over exported EFG 2 tree",
        "comparison_tolerance": COMPARISON_TOLERANCE,
        "solver_decimal_digits": decimal_digits,
        "reference_value_player_0": float(reference_value),
        "gambit_value_player_0": value,
        "value_absolute_difference": value_difference,
        "original_game_br_exploitability": br_gap,
        "original_game_br_method": br_method,
        "information_sets": [len(info_ids[0]), len(info_ids[1])],
        "nodes_exported": counts["nodes"],
    }
