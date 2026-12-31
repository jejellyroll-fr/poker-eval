"""Bounded outcome-sampling traversal for small research games."""

import math

from research.discounted_deep_cfr.kernels import (
    advantages, baseline_values, sampling_policy,
)


def index_histories(game, max_nodes):
    """Index full decision histories for the training-only value baseline."""
    histories, states = {}, []
    stack = [game.new_initial_state()]
    count = 0
    while stack:
        state = stack.pop()
        count += 1
        if count > max_nodes:
            raise ValueError("history index exceeds --max-nodes")
        if state.is_terminal():
            continue
        if state.is_chance_node():
            stack.extend(state.child(a) for a, _ in state.chance_outcomes())
        else:
            key = tuple(state.history())
            if key in histories:
                raise ValueError("duplicate full history")
            histories[key] = len(states)
            states.append(state)
            stack.extend(state.child(a) for a in state.legal_actions())
    return histories, states


def traverse(root, player, epsilon, rng, strategy, baseline, histories,
             advantage_samples, strategy_samples, value_samples, iteration, utility_scale=1.0):
    """Sample one trajectory, retaining player-relative advantages and Q targets.

    `strategy(state, player)` returns probabilities in legal-action order.
    `baseline(history_id, legal)` returns player-zero values in the same order.
    """
    def advance_chance(state):
        while state.is_chance_node():
            outcomes = state.chance_outcomes()
            actions, probabilities = zip(*outcomes)
            state = state.child(int(rng.choice(actions, p=probabilities)))
        return state

    def visit(state, traverser_reach):
        if state.is_terminal():
            return float(state.returns()[player]) / utility_scale
        actor = state.current_player()
        legal = state.legal_actions(actor)
        sigma = strategy(state, actor)
        xi = sampling_policy(sigma, epsilon, actor == player)
        selected = int(rng.choice(len(legal), p=xi))
        history_id = histories[tuple(state.history())]
        child = advance_chance(state.child(legal[selected]))
        next_id = None if child.is_terminal() else histories[tuple(child.history())]
        terminal_utility = float(child.returns()[0]) / utility_scale if child.is_terminal() else 0.0
        value_samples.append((history_id, legal[selected], next_id, terminal_utility))
        next_reach = traverser_reach * xi[selected] if actor == player else traverser_reach
        child_value = visit(child, next_reach)
        sign = 1 if player == 0 else -1
        values = baseline_values([sign * q for q in baseline(history_id, legal)], xi,
                                 selected, child_value)
        if actor == player:
            advantage_samples.append((state.information_state_tensor(actor), legal,
                                      advantages(sigma, values)))
        else:
            if traverser_reach <= 0 or not math.isfinite(1.0 / traverser_reach):
                raise ValueError("invalid traverser sampling reach")
            # Opponent visitation already includes its own reach. Remove the
            # traverser's exploratory reach to recover realization weighting.
            strategy_samples(iteration, actor, state.information_state_tensor(actor), legal,
                             sigma, 1.0 / traverser_reach)
        return sum(p * value for p, value in zip(sigma, values))

    return visit(advance_chance(root), 1.0)


def estimator_moments(root, player, epsilon, strategy, baseline, histories, utility_scale=1.0):
    """Enumerate the mean and variance of the root return estimator.

    The policy and baseline must remain fixed throughout the calculation.
    This diagnostic is intended only for the already bounded game tree.
    """
    sign = 1 if player == 0 else -1

    def visit(state):
        if state.is_terminal():
            return float(state.returns()[player]) / utility_scale, 0.0
        if state.is_chance_node():
            branches = [(p, visit(state.child(a))) for a, p in state.chance_outcomes() if p > 0]
        else:
            actor = state.current_player()
            legal = state.legal_actions(actor)
            sigma = strategy(state, actor)
            xi = sampling_policy(sigma, epsilon, actor == player)
            q = [sign * value for value in baseline(histories[tuple(state.history())], legal)]
            center = sum(p * value for p, value in zip(sigma, q))
            branches = []
            for index, probability in enumerate(xi):
                if probability == 0:
                    continue
                mean, variance = visit(state.child(legal[index]))
                scale = sigma[index] / probability
                branches.append((probability, (center + scale * (mean - q[index]), scale ** 2 * variance)))
        mean = sum(p * moments[0] for p, moments in branches)
        variance = sum(p * (moments[1] + (moments[0] - mean) ** 2) for p, moments in branches)
        return mean, variance

    return visit(root)
