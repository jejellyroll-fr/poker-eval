#!/usr/bin/env python3
"""Bounded tree-to-sequence-form zero-sum equilibrium reference."""

import argparse
import itertools
import json
import math
import os
import shutil
import sys
import time
from pathlib import Path

import numpy as np
import pyspiel
from scipy.optimize import linprog
from scipy.sparse import csr_matrix
from open_spiel.python import policy
from open_spiel.python.algorithms import exploitability


def _json_default(value):
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(f"unsupported report value: {type(value).__name__}")

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.sequence_form.fixture import load_sequence_form_game


class SequenceFormOracle:
    """Enumerate a finite perfect-recall tree and solve its sequence-form LPs."""

    CERTIFICATE_TOLERANCE = 1e-7
    MAX_EXHAUSTIVE_BR_STRATEGIES = 100000
    MAX_EXHAUSTIVE_BR_NODE_VISITS = 2000000

    def __init__(self, game, max_nodes, max_sequences, max_matrix_cells,
                 max_dense_cells):
        self.game = game
        self.max_nodes = max_nodes
        self.max_sequences = max_sequences
        self.max_matrix_cells = max_matrix_cells
        self.max_dense_cells = max_dense_cells
        self.nodes = 0
        self.terminals = 0
        self.infosets = [{}, {}]
        self.sequence_ids = [{}, {}]
        self.sequence_keys = [[("root",)], [("root",)]]
        self.payoff_terms = []
        self.chance_support_cache = {}
        self.zero_probability_chance_outcomes_skipped = 0

    @staticmethod
    def _close(a, b, tol=1e-10):
        return abs(a - b) <= tol * max(1.0, abs(a), abs(b))

    def _sequence_id(self, player, info_state, action):
        key = (info_state, int(action))
        if key not in self.sequence_ids[player]:
            sequence_id = len(self.sequence_keys[player])
            self.sequence_ids[player][key] = sequence_id
            self.sequence_keys[player].append(key)
            if len(self.sequence_keys[player]) > self.max_sequences:
                raise ValueError("sequence limit exceeded")
        return self.sequence_ids[player][key]

    def _walk(self, state, own_sequences, chance_reach):
        self.nodes += 1
        if self.nodes > self.max_nodes:
            raise ValueError("node limit exceeded")
        if state.is_terminal():
            self.terminals += 1
            returns = state.returns()
            if len(returns) != 2 or not self._close(returns[0] + returns[1], 0.0):
                raise ValueError("only two-player zero-sum terminal utilities are supported")
            self.payoff_terms.append((own_sequences[0], own_sequences[1],
                                      chance_reach * float(returns[0])))
            return

        if state.is_chance_node():
            outcomes = state.chance_outcomes()
            total = sum(float(probability) for _, probability in outcomes)
            if not self._close(total, 1.0):
                raise ValueError("chance probabilities at a node do not sum to one")
            positive_outcomes = []
            for action, probability in outcomes:
                probability = float(probability)
                if not math.isfinite(probability) or probability < 0.0:
                    raise ValueError("chance probabilities must be finite and nonnegative")
                if probability == 0.0:
                    self.zero_probability_chance_outcomes_skipped += 1
                    continue
                positive_outcomes.append((action, probability))
                self._walk(state.child(action), own_sequences,
                           chance_reach * probability)
            if len(outcomes) > self.MAX_EXHAUSTIVE_BR_STRATEGIES:
                self.chance_support_cache[tuple(state.history())] = tuple(positive_outcomes)
            return

        player = state.current_player()
        if player not in (0, 1):
            raise ValueError("only two-player sequential games are supported")
        info_state = state.information_state_string(player)
        legal_actions = tuple(sorted(int(action) for action in state.legal_actions(player)))
        if not legal_actions:
            raise ValueError("nonterminal decision state has no legal action")
        record = self.infosets[player].get(info_state)
        if record is None:
            record = {"parent": own_sequences[player], "actions": legal_actions}
            self.infosets[player][info_state] = record
        elif (record["parent"] != own_sequences[player]
              or record["actions"] != legal_actions):
            raise ValueError("imperfect recall or inconsistent legal actions at an information set")

        for action in legal_actions:
            next_sequences = list(own_sequences)
            next_sequences[player] = self._sequence_id(player, info_state, action)
            self._walk(state.child(action), tuple(next_sequences), chance_reach)

    def _flow_matrix(self, player):
        infos = sorted(self.infosets[player].items())
        rows = 1 + len(infos)
        matrix = np.zeros((rows, len(self.sequence_keys[player])), dtype=np.float64)
        rhs = np.zeros(rows, dtype=np.float64)
        matrix[0, 0] = 1.0
        rhs[0] = 1.0
        row_by_info = {}
        for row, (info_state, record) in enumerate(infos, start=1):
            row_by_info[info_state] = row
            matrix[row, record["parent"]] = -1.0
            for action in record["actions"]:
                matrix[row, self.sequence_ids[player][(info_state, action)]] += 1.0
        return csr_matrix(matrix), rhs, infos

    def _payoff_matrix(self):
        n0, n1 = map(len, self.sequence_keys)
        if n0 * n1 > self.max_matrix_cells:
            raise ValueError("dense payoff matrix cell limit exceeded")
        matrix = np.zeros((n0, n1), dtype=np.float64)
        for seq0, seq1, payoff in self.payoff_terms:
            matrix[seq0, seq1] += payoff
        return matrix

    def _check_dense_allocation_limit(self, n0, n1, rows0, rows1):
        # Bound the dense flow matrices, payoff matrix, and all dense LP
        # constraint matrices before any of them are allocated.
        dense_cells = (
            rows0 * n0 + rows1 * n1 + n0 * n1
            + n1 * (n0 + rows1) + rows0 * (n0 + rows1)
            + n0 * (rows0 + n1) + rows1 * (rows0 + n1)
        )
        if dense_cells > self.max_dense_cells:
            raise ValueError(
                "dense LP allocation limit exceeded: {} cells requested, "
                "limit is {}".format(dense_cells, self.max_dense_cells))

    @staticmethod
    def _residual(matrix, x, rhs):
        return float(np.max(np.abs(matrix @ x - rhs)))

    @staticmethod
    def _require_residual(name, value, tolerance=CERTIFICATE_TOLERANCE):
        value = float(value)
        if not math.isfinite(value) or value < 0.0 or value > tolerance:
            raise RuntimeError(
                "{} failed: {} exceeds tolerance {}".format(
                    name, value, tolerance))

    @staticmethod
    def _validate_behavior_strategy(strategy, infos,
                                    tolerance=CERTIFICATE_TOLERANCE):
        for info_state, record in infos:
            probabilities = strategy.get(info_state)
            if probabilities is None or set(probabilities) != set(record["actions"]):
                raise RuntimeError("behavior strategy has missing or extra actions")
            values = [float(probabilities[action]) for action in record["actions"]]
            if (not all(math.isfinite(value) and value >= -tolerance
                        for value in values) or
                    abs(sum(values) - 1.0) > tolerance):
                raise RuntimeError("behavior strategy probabilities are invalid")

    @staticmethod
    def _require_nonnegative_realization(name, realization,
                                         tolerance=CERTIFICATE_TOLERANCE):
        values = np.asarray(realization, dtype=np.float64)
        if (not np.all(np.isfinite(values)) or
                (values.size and float(np.min(values)) < -tolerance)):
            raise RuntimeError(name + " contains invalid realization mass")

    def solve(self):
        game_type = self.game.get_type()
        if self.game.num_players() != 2:
            raise ValueError("only two-player games are supported")
        if game_type.dynamics != pyspiel.GameType.Dynamics.SEQUENTIAL:
            raise ValueError("simultaneous games are unsupported")
        if game_type.utility != pyspiel.GameType.Utility.ZERO_SUM:
            raise ValueError("only zero-sum games are supported")

        root = self.game.new_initial_state()
        self._walk(root, (0, 0), 1.0)
        n0, n1 = map(len, self.sequence_keys)
        rows0 = 1 + len(self.infosets[0])
        rows1 = 1 + len(self.infosets[1])
        self._check_dense_allocation_limit(n0, n1, rows0, rows1)
        e0, b0, infos0 = self._flow_matrix(0)
        e1, b1, infos1 = self._flow_matrix(1)
        payoff = self._payoff_matrix()

        # max e1'u subject to E1'u - A'x <= 0, E0x=b0, x>=0, u free.
        # This is player 0's maximin: its sequence plan maximizes its own payoff.
        c0 = np.concatenate((np.zeros(n0), -b1))
        aub0 = np.hstack((-payoff.T, e1.T.toarray()))
        aeq0 = np.hstack((e0.toarray(), np.zeros((e0.shape[0], e1.shape[0]))))
        result0 = linprog(c0, A_ub=aub0, b_ub=np.zeros(n1), A_eq=aeq0, b_eq=b0,
                          bounds=[(0.0, None)] * n0 + [(None, None)] * e1.shape[0],
                          method="highs")
        if not result0.success:
            raise RuntimeError("player-0 sequence-form LP failed: " + result0.message)
        x = result0.x[:n0]
        self._require_nonnegative_realization("player-0 realization plan", x)

        # min e0'v subject to Ay - E0'v <= 0, E1y=b1, y>=0.
        # This is player 1's dual minimization of player 0's payoff.
        c1 = np.concatenate((b0, np.zeros(n1)))
        aub1 = np.hstack((-e0.T.toarray(), payoff))
        aeq1 = np.hstack((np.zeros((e1.shape[0], e0.shape[0])), e1.toarray()))
        result1 = linprog(c1, A_ub=aub1, b_ub=np.zeros(n0), A_eq=aeq1, b_eq=b1,
                          bounds=[(None, None)] * e0.shape[0] + [(0.0, None)] * n1,
                          method="highs")
        if not result1.success:
            raise RuntimeError("player-1 sequence-form LP failed: " + result1.message)
        y = result1.x[e0.shape[0]:]
        self._require_nonnegative_realization("player-1 realization plan", y)
        value0 = float(b1 @ result0.x[n0:])
        value1 = float(b0 @ result1.x[:e0.shape[0]])
        strategies = [self._behavior_strategy(0, x, infos0),
                      self._behavior_strategy(1, y, infos1)]
        flow_residuals = [self._residual(e0, x, b0), self._residual(e1, y, b1)]
        inequality_residuals = [
            float(max(0.0, np.max(aub0 @ result0.x))),
            float(max(0.0, np.max(aub1 @ result1.x))),
        ]
        for player, mapping in enumerate(strategies):
            self._validate_behavior_strategy(mapping, [infos0, infos1][player])
        self._require_residual("player-0 realization flow", flow_residuals[0])
        self._require_residual("player-1 realization flow", flow_residuals[1])
        self._require_residual("player-0 LP inequality", inequality_residuals[0])
        self._require_residual("player-1 LP inequality", inequality_residuals[1])
        self._require_residual("sequence-form duality gap", abs(value0 - value1))
        profile = _ProfilePolicy(self.game, strategies)
        profile_value = self._expected_profile_payoff(root, profile)
        self._require_residual("original-game expected payoff",
                               abs(profile_value - value0))
        br_exploitability = self._exhaustive_original_game_exploitability(
            root, strategies, [infos0, infos1], profile_value)
        br_method = "exhaustive_pure_strategy"
        if br_exploitability is None:
            if self.zero_probability_chance_outcomes_skipped:
                br_exploitability = self._sequence_form_original_game_exploitability(
                    e0, b0, e1, b1, x, y, profile_value)
                br_method = "sequence_form_exact_best_response"
            else:
                try:
                    br_exploitability = float(
                        exploitability.exploitability(self.game, profile))
                    br_method = "openspiel_exact_best_response"
                except pyspiel.SpielError:
                    br_exploitability = self._sequence_form_original_game_exploitability(
                        e0, b0, e1, b1, x, y, profile_value)
                    br_method = "sequence_form_exact_best_response"
        self._require_residual("original-game best-response exploitability",
                               br_exploitability)
        report = {
            "algorithm": "sequence_form_saddle_lp",
            "reference": "OpenSpiel v1.2 tree enumeration + SciPy HiGHS LP",
            "game": game_type.short_name,
            "scope": "finite two-player sequential zero-sum perfect-recall game",
            "value_player_0": value0,
            "value_player_1_lp": value1,
            "expected_profile_payoff_player_0": profile_value,
            "duality_gap": abs(value0 - value1),
            "br_exploitability": br_exploitability,
            "original_game_br_method": br_method,
            "zero_probability_chance_outcomes_skipped":
                self.zero_probability_chance_outcomes_skipped,
            "player_0_flow_residual": flow_residuals[0],
            "player_1_flow_residual": flow_residuals[1],
            "minimum_realization_mass": float(min(np.min(x), np.min(y))),
            "lp_player_0_inequality_residual": inequality_residuals[0],
            "lp_player_1_inequality_residual": inequality_residuals[1],
            "nodes_enumerated": self.nodes,
            "terminal_histories": self.terminals,
            "sequences": [n0, n1],
            "information_sets": [len(infos0), len(infos1)],
            "zero_reach_information_sets": [
                self._zero_reach_count(0, x, infos0),
                self._zero_reach_count(1, y, infos1),
            ],
            "linear_programs": [result0.message, result1.message],
        }
        report["policy"] = [
            {"player": player, "information_state": info,
             "actions": {str(a): probability for a, probability in probs.items()}}
            for player, mapping in enumerate(strategies)
            for info, probs in sorted(mapping.items())
        ]
        return report

    def _behavior_strategy(self, player, realization, infos):
        strategy = {}
        for info_state, record in infos:
            parent = realization[record["parent"]]
            if parent > 1e-12:
                probs = [realization[self.sequence_ids[player][(info_state, action)]] / parent
                         for action in record["actions"]]
                if (not all(math.isfinite(probability) and probability >=
                            -self.CERTIFICATE_TOLERANCE for probability in probs)):
                    raise RuntimeError("realization plan has invalid action mass")
                action_mass = sum(
                    realization[self.sequence_ids[player][(info_state, action)]]
                    for action in record["actions"])
                if abs(action_mass - parent) > self.CERTIFICATE_TOLERANCE:
                    raise RuntimeError("realization flow does not normalize actions")
                total = sum(probs)
                if total <= 0 or not math.isfinite(total):
                    raise RuntimeError("invalid behavior strategy conversion")
                probs = [max(0.0, probability) / total for probability in probs]
            else:
                probs = [1.0 / len(record["actions"])] * len(record["actions"])
            strategy[info_state] = dict(zip(record["actions"], probs))
        return strategy

    def _expected_profile_payoff(self, state, profile):
        if state.is_terminal():
            returns = state.returns()
            if len(returns) != 2 or not self._close(returns[0] + returns[1], 0.0):
                raise ValueError("only two-player zero-sum terminal utilities are supported")
            return float(returns[0])
        if state.is_chance_node():
            return sum(float(probability) * self._expected_profile_payoff(
                state.child(action), profile)
                       for action, probability in self._positive_chance_outcomes(state))
        player = state.current_player()
        action_probabilities = profile.action_probabilities(state, player)
        return sum(float(action_probabilities[action]) * self._expected_profile_payoff(
            state.child(action), profile)
                   for action in state.legal_actions(player))

    def _positive_chance_outcomes(self, state):
        history = tuple(state.history())
        cached = self.chance_support_cache.get(history)
        if cached is not None:
            return cached
        return tuple((action, float(probability))
                     for action, probability in state.chance_outcomes()
                     if probability > 0.0)

    @staticmethod
    def _pure_strategy_count(infos, limit):
        count = 1
        for _, record in infos:
            count *= len(record["actions"])
            if count > limit:
                return count
        return count

    def _exhaustive_original_game_exploitability(self, root, strategies,
                                                player_infos, profile_value):
        strategy_counts = [self._pure_strategy_count(
            infos, self.MAX_EXHAUSTIVE_BR_STRATEGIES) for infos in player_infos]
        if any(count > self.MAX_EXHAUSTIVE_BR_STRATEGIES
               for count in strategy_counts):
            return None
        estimated_node_visits = self.nodes * sum(strategy_counts)
        if estimated_node_visits > self.MAX_EXHAUSTIVE_BR_NODE_VISITS:
            return None

        best_response_values = []
        for responder in (0, 1):
            infos = player_infos[responder]
            action_rows = [record["actions"] for _, record in infos]
            best_value = -math.inf if responder == 0 else math.inf
            for selected_actions in itertools.product(*action_rows):
                pure_plan = {
                    info_state: action
                    for (info_state, _), action in zip(infos, selected_actions)
                }

                def response_value(state):
                    if state.is_terminal():
                        return float(state.returns()[0])
                    if state.is_chance_node():
                        return sum(float(probability) * response_value(
                            state.child(action))
                                   for action, probability
                                   in self._positive_chance_outcomes(state))
                    player = state.current_player()
                    info_state = state.information_state_string(player)
                    if player == responder:
                        return response_value(state.child(pure_plan[info_state]))
                    action_probabilities = _strict_strategy_lookup(
                        strategies[player], info_state)
                    return sum(float(action_probabilities[action]) * response_value(
                        state.child(action))
                               for action in state.legal_actions(player))

                value = response_value(root)
                if responder == 0:
                    best_value = max(best_value, value)
                else:
                    best_value = min(best_value, value)
            best_response_values.append(best_value)

        improvement_0 = max(0.0, best_response_values[0] - profile_value)
        improvement_1 = max(0.0, profile_value - best_response_values[1])
        return 0.5 * (improvement_0 + improvement_1)

    def _sequence_form_original_game_exploitability(self, e0, b0, e1, b1,
                                                    realization0, realization1,
                                                    profile_value):
        """Solve exact best-response LPs over independently enumerated terminals."""
        n0, n1 = map(len, self.sequence_keys)
        objective0 = np.zeros(n0, dtype=np.float64)
        objective1 = np.zeros(n1, dtype=np.float64)
        for sequence0, sequence1, payoff in self.payoff_terms:
            objective0[sequence0] += payoff * realization1[sequence1]
            objective1[sequence1] += payoff * realization0[sequence0]

        response0 = linprog(
            -objective0, A_eq=e0, b_eq=b0, bounds=[(0.0, None)] * n0,
            method="highs")
        if not response0.success:
            raise RuntimeError("player-0 original-game best-response LP failed: "
                               + response0.message)
        response1 = linprog(
            objective1, A_eq=e1, b_eq=b1, bounds=[(0.0, None)] * n1,
            method="highs")
        if not response1.success:
            raise RuntimeError("player-1 original-game best-response LP failed: "
                               + response1.message)
        self._require_residual("player-0 best-response flow",
                               self._residual(e0, response0.x, b0))
        self._require_residual("player-1 best-response flow",
                               self._residual(e1, response1.x, b1))
        br_value0 = -float(response0.fun)
        br_value1 = float(response1.fun)
        improvement0 = max(0.0, br_value0 - profile_value)
        improvement1 = max(0.0, profile_value - br_value1)
        return 0.5 * (improvement0 + improvement1)

    def _zero_reach_count(self, player, realization, infos):
        return sum(realization[record["parent"]] <= 1e-12 for _, record in infos)


class _ProfilePolicy(policy.Policy):
    def __init__(self, game, strategies):
        super().__init__(game, [0, 1])
        self.strategies = strategies

    def action_probabilities(self, state, player_id=None):
        player = state.current_player() if player_id is None else player_id
        info_state = state.information_state_string(player)
        return _strict_strategy_lookup(self.strategies[player], info_state)


def _strict_strategy_lookup(strategies, info_state):
    try:
        return strategies[info_state]
    except KeyError as error:
        raise RuntimeError(
            "missing strategy for information state: " + info_state
        ) from error


def _json_default(value):
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError("unsupported JSON value: " + type(value).__name__)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", help="OpenSpiel game name (defaults to the Kuhn fixture)")
    parser.add_argument("--fixture", help="shared fixture manifest JSON")
    parser.add_argument("--max-nodes", type=int, default=200000)
    parser.add_argument("--max-sequences", type=int, default=20000)
    parser.add_argument("--max-matrix-cells", type=int, default=10000000)
    parser.add_argument("--max-dense-cells", type=int, default=10000000)
    parser.add_argument(
        "--gambit-lp",
        help="optional Gambit gambit-lp executable for an independent EFG cross-check")
    parser.add_argument("--gambit-timeout", type=float, default=120.0,
                        help="time limit in seconds for the optional Gambit solve")
    parser.add_argument("--gambit-decimals", type=int, default=12,
                        help="decimal precision used by the Gambit LP solver")
    parser.add_argument("--output", default="/output/report.json")
    args = parser.parse_args()
    try:
        game, fixture = load_sequence_form_game(args.game, args.fixture)
    except (ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from error
    started = time.perf_counter()
    limits = (args.max_nodes, args.max_sequences, args.max_matrix_cells,
              args.max_dense_cells)
    if min(limits) <= 0:
        parser.error("all resource limits must be positive")
    if args.gambit_timeout <= 0 or not math.isfinite(args.gambit_timeout):
        parser.error("--gambit-timeout must be finite and positive")
    if not 6 <= args.gambit_decimals <= 16:
        parser.error("--gambit-decimals must be between 6 and 16")
    report = SequenceFormOracle(game, args.max_nodes, args.max_sequences,
                                args.max_matrix_cells,
                                args.max_dense_cells).solve()
    if args.gambit_lp:
        gambit_executable = shutil.which(args.gambit_lp)
        if gambit_executable is None:
            parser.error("Gambit executable not found: " + args.gambit_lp)
        try:
            from gambit_crosscheck import cross_check_with_gambit
            report["external_cross_check"] = cross_check_with_gambit(
                game, gambit_executable, report["value_player_0"],
                args.max_nodes, args.gambit_timeout, args.gambit_decimals,
                SequenceFormOracle(
                    game, args.max_nodes, args.max_sequences,
                    args.max_matrix_cells, args.max_dense_cells))
        except (RuntimeError, ValueError, OSError) as error:
            raise SystemExit("Gambit cross-check failed: {}".format(error)) from error
    report["fixture"] = fixture
    report["elapsed_seconds"] = time.perf_counter() - started
    output_dir = os.path.dirname(args.output)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, sort_keys=True, default=_json_default)
        stream.write("\n")
    print(json.dumps({key: value for key, value in report.items() if key != "policy"},
                     sort_keys=True, default=_json_default))


if __name__ == "__main__":
    main()
