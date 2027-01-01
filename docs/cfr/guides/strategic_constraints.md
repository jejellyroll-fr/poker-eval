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

## Real card and range NLHE river example

`research/strategic_constraints/fixtures/heads_up_nlhe_river_card_range_v1.source.json`
is a bounded heads-up river source manifest with real cards and weighted
ranges:

- board: `9s Ts Jh Qd 2c`;
- hero range: `Kc4c` and `AhAd` at equal weight;
- opponent range: `Kh5h` at weight 2 and `4c7d` at weight 1;
- pot 20 chips, bet 10 chips, and `Kh5h` calls a bet at 80% while `4c7d` folds;
- hero can check for showdown or bet half the pot, with a 60% minimum
  bet-frequency constraint.

`research/strategic_constraints/nlhe_river_example.py` expands the three legal
weighted deals into exact finite-decimal chance probabilities (`2/5`, `2/5`,
`1/5`) and derives every terminal payoff from an independent exact
seven-card Hold'em evaluator. The generated campaign fixture is
`fixtures/heads_up_nlhe_river_card_range_v1.json`; rebuild it with:

```bash
python3 research/strategic_constraints/nlhe_river_example.py \
  research/strategic_constraints/fixtures/heads_up_nlhe_river_card_range_v1.source.json \
  --output research/strategic_constraints/fixtures/heads_up_nlhe_river_card_range_v1.json
python3 research/strategic_constraints/constrained_equilibrium.py \
  research/strategic_constraints/fixtures/heads_up_nlhe_river_card_range_v1.json \
  --output build/strategic-constraints-nlhe-river-report.json
```

The exact oracle gives `-6/5` chips for the unconstrained best response with a
`2/5` bet frequency. The 60% constraint forces `AhAd` to bet `1/3` of the time
and raises the bet frequency to `3/5`; constrained utility is `-26/15` and the
constraint cost is `8/15`. The optional campaign block `board_cards` carries
the river board into the report and #455 decision contexts (`street_id: 3`,
`board_card_count: 5`, canonical `board_mask`).

## Solver v3 port, locks and #455 analysis contracts

`research/strategic_constraints/solver_bridge.py` connects the adapter to the
existing solver v3 surface without changing production solver code:

- `CampaignSolverV3Port` implements the `pe_vector_game_t` Python callbacks
  (`is_terminal`, chance callbacks, `acting_player`, `action_count`,
  `infoset_key`, `apply_action`, `terminal_values`) for
  `pypokereval.solver_v3_create` / `solver_v3_run`. Forced posts are exposed
  as deterministic one-outcome chance nodes. Infoset keys are deterministic
  SHA-256 prefixes and are shared with the #455 `hand_id` (`0x%016x`).
- `FrozenPolicySolverV3Port` adds the optional `strategy` callback for a
  report policy (`constrained_optimal` or `unconstrained_br`).
- Fixed campaign locks export as freeze-mode complete distributions against
  the existing lock contract (`PE_INFOSET_LOCKED`, `PE_VALUES_LOCKED`, legacy
  `cfr_storage_set_locked_strategy`). Aggregate constraints stay separate from
  fixed locks. Periodic relock (#147/#148) and EV-loss relock claims are
  explicitly unsupported for aggregate constraints.
- `analysis_contract.py` mirrors the #455 eligibility classifier and emits
  `pe-strategy-analysis-row/v1` rows with `pe-strategy-context/v1` identities.
  There is one row per optimizer decision-node occurrence, with
  `hand_mapping: "abstraction_key"`, realization-reach weights from exact
  finite-tree enumeration, and `conditional_action_ev_available: false`.
  Rows never claim concrete cards, verified context artifacts, conditional
  action EV, or full-tree navigation; contexts that do not support display or
  weighted aggregation are refused by the eligibility rules.

Emit the analysis rows from the CLI:

```bash
python3 research/strategic_constraints/constrained_equilibrium.py \
  research/strategic_constraints/fixtures/six_seat_nlhe_participation_v1.json \
  --output build/strategic-constraints-report.json \
  --analysis-jsonl build/strategic-constraints-rows.jsonl
```

Non-canonical action IDs such as `limp` or `raise` can be mapped explicitly
with the optional campaign block `analysis.action_descriptors`; the mapped
descriptor must use the #455 canonical action descriptor format. The
`--analysis-policy` option selects `constrained_optimal` (default) or
`unconstrained_br`.

## Assumptions and unsupported cases

- Only `one_hand` scope is supported. `session_window` and
  `position_distribution` constraints are rejected.
- Constraints that couple multiple actors are rejected. Such games need a
  separate equilibrium concept and unilateral-deviation analysis.
- The adapter supports Hold'em fixtures only. PLO4 is rejected explicitly.
- Policy-dependent zero conditioning reach is rejected as unsupported;
  aggregate constraints require positive conditioning reach under every
  feasible policy.
- The synthetic six-seat fixture uses caller-supplied finite game payoffs.
  The real-card/range river example derives its payoffs from an exact local
  seven-card Hold'em evaluator; neither fixture is derived from a production
  solver tree.
- Aggregate frequencies do not identify a unique hand-level strategy.
- No empirical population uncertainty, live assistance or mandatory new
  production solver architecture is introduced.
