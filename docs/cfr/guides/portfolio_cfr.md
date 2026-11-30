# Local portfolio of regret minimizers

Issue #357, stage 1: `pe_portfolio_experts.h` provides a domain-only
full-information Hedge meta-controller for one information set and a fixed
action set. The caller owns each expert's state and supplies the experts'
current row-major policies. The module mixes those policies using weights
from prior rounds, receives one shared action-utility vector from the
actually played profile, scores every expert against that same vector, then
updates the weights for the next round.

Utilities must remain inside the fixed range declared at construction. Each
expert policy must be a probability simplex. The returned mixed reward is
computed from the played mixture and shared utility vector; it is also the
weight-average expert reward up to floating-point rounding. No independent
expert trajectory or fabricated counterfactual payoff is evaluated.

For utilities in a fixed range of width `R`, the meta-controller reports the
standard full-information Hedge bound versus the best fixed expert on that
same sequence:

```text
R * (ln(K) / eta + eta * T / 8)
```

where `K` is the number of experts, `eta` is the learning rate on normalized
utilities, and `T` is the number of completed rounds. If a designated
reference expert itself has external regret at most `B_ref(T)` against the
same action-utility sequence, then the played policy's regret against the
best fixed action is at most `B_ref(T)` plus this meta-regret bound. This
decomposition depends on shared full-information feedback and the stated
update order. The module does not prove `B_ref`, CFR's global regret
decomposition, or transfer to varying counterfactual reach, weighted
averaging, DCFR, or alternating updates.

The primitive is not wired into the solver traversal and does not select or
implement a regret-minimizer expert. Per-infoset state, simultaneous expert
updates, CFR averaging semantics, checkpoint/restart, memory accounting,
adversarial tests, and Kuhn/Leduc or PLO experiments remain follow-up work.
No production default changes and no performance claim is made.
