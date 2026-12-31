"""Shared execution and checkpoint handling for sequence-form references."""

try:
    from . import first_order_state as state_ops
except ImportError:
    import first_order_state as state_ops


def run(algorithm, payoff, flow0, rhs0, flow1, rhs1, uniform0, uniform1,
        project, tolerance, iterations, source, resume=None, checkpoint=None):
    if iterations <= 0:
        raise ValueError("iterations must be positive")
    state = state_ops.initialize(algorithm, payoff, flow0, rhs0, flow1, rhs1,
                                 uniform0, uniform1, project, tolerance, source, resume=bool(resume))
    if resume:
        state = state_ops.load(resume, state, flow0, rhs0, flow1, rhs1)
    for _ in range(iterations):
        state_ops.advance(state, payoff, flow0, rhs0, flow1, rhs1, project, tolerance)
    if checkpoint:
        state_ops.save(checkpoint, state)
    return state_ops.solution(state), state
