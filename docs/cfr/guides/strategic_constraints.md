# Reach-Weighted Strategic Constraints (#531)

`research/strategic_constraints/constrained_equilibrium.py` is an offline
research adapter for per-hand aggregate policy constraints on a bounded finite
extensive-form game. It computes exact reach-weighted event probabilities and
compares a constrained single-actor policy with the unconstrained best response
against a frozen opponent model.

## Contract

`research/strategic_constraints/constraint_campaign.schema.json` defines the
campaign format `pe-strategic-constraint-campaign/v1`. Each constraint uses
`pe-strategic-constraint/v1` with:

- actor, scope `one_hand`, units `probability`, and declared lower/upper bounds;
- an event predicate (`voluntary_investment` or `action_taken`);
- a conditioning predicate (`decision_opportunity`, `all_hands`, or
  `reached_infoset`);
- explicit game, utility unit, opponent policy, locks, reach provenance and
  resource limits.

The weighted value is `sum(reach(h) * I_event(h)) / sum(reach(h) *
I_conditioning(h))`, evaluated with exact rational arithmetic. It is not an
unweighted mean of node frequencies. A voluntary investment is counted once
per hand. Forced posts are separate nodes and never count as voluntary
investments or voluntary decision opportunities.

Fixed per-infoset locks are validated separately from aggregate constraints.
The adapter rejects contradictory locks, malformed or out-of-range bounds,
unknown infosets or actions, infeasible lock-and-flow systems, missing
conditioning reach, and policy-dependent zero conditioning reach.

## Oracle and diagnostics

The adapter builds a sequence-form realization plan and solves it with an exact
rational two-phase simplex. It reports the original utility separately from
constraint residuals and dual-free BR bounds:

- constrained utility never exceeds the unconstrained lock-feasible BR utility;
- behavioral policy evaluation is checked independently against the
  sequence-form evaluation;
- an infeasible aggregate bound returns `status: "infeasible"` with no
  constrained policy;
- no two-player Nash certificate is produced. The equilibrium concept is
  single-actor constrained optimization against a frozen opponent model.

Run the checked-in six-seat bounded Hold'em participation fixture:

```bash
python3 research/strategic_constraints/constrained_equilibrium.py \
  research/strategic_constraints/fixtures/six_seat_nlhe_participation_v1.json \
  --output build/strategic-constraints-report.json
```

The fixture is a synthetic six-seat preflop tree with two forced blind posts,
three opponent seats, one optimizer seat with four reachable infosets, and a
40% minimum VPIP constraint. It is a bounded research fixture, not a full NLHE
tree or population claim.

## Assumptions and unsupported cases

- Only `one_hand` scope is supported. `session_window` and
  `position_distribution` constraints are rejected.
- Constraints that couple multiple actors are rejected. Such games need a
  separate equilibrium concept and unilateral-deviation analysis.
- The adapter supports Hold'em fixtures only. PLO4 is rejected explicitly.
- Policy-dependent zero conditioning reach is rejected as unsupported;
  aggregate constraints require positive conditioning reach under every
  feasible policy.
- Payoffs are caller-supplied finite game payoffs. They are not derived from a
  production solver tree.
- Aggregate frequencies do not identify a unique hand-level strategy.
- No empirical population uncertainty, live assistance or mandatory new
  production solver architecture is introduced.
