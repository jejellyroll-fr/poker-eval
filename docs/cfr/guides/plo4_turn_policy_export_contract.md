# PLO4 turn policy export boundary

## Current native boundary

`pe-plo4-lane-a` accepts a four-card turn board for a solve, but its versioned
tree-manifest and frozen-profile path is a river-tree path. In
`tools/pe_plo4_lane_a.c`, `--frozen-strategy` requires tree mode, and tree mode
rejects boards with four cards. `cert_validate_weighted_ranges()` in
`src/solver/domain/plo4_certification.c` likewise requires a five-card board.

The turn-board solver path does not currently expose its decision policy. The
turn branch of `build_ranges()` precomputes showdown strengths for every
unseen river and the solver consumes those values at terminal evaluation.
`pe_omaha_turn_range_values_frozen()` is a value/chance operator: it does not
export actions, histories, or policy rows. Existing turn chance documentation
states that the operator is not a turn betting tree or turn certificate.

Therefore a four-card turn solve cannot currently provide the frozen per-combo
policy that a real turn-to-river composition needs. The closest output from
existing APIs is the turn terminal value and chance mass; it is not strategy
evidence. This gap also means #610 composition semantics cannot be faithfully
applied across turns yet: action history, seat, contributions, stacks, and
reach must be carried into the river continuation.

## Independently testable chance foundation

`research/strategy_generalization/turn_river_chance.py` now enumerates
compatible weighted private-hand pairs and the legal river cards for each
pair. For a four-card turn board and two disjoint four-card hands, it verifies
40 legal rivers and assigns `1/40` conditional chance to each. The marginal
river distribution is weighted by the compatible joint range mass. The
regression fixture has nine compatible pairs and 40 runouts per pair. Private
hands are identified independent of card ordering, positive weights are
multiplied with decimal arithmetic so finite inputs do not underflow or
overflow, and an explicit 4,096-pair Cartesian cap is checked before pair
rows are materialized. `joint_weight` and `joint_weighted_mass` are JSON
numbers when representable as finite floats and decimal strings otherwise.

This foundation does not export a native solver policy, traverse betting
actions, propagate action reach, resolve river continuation policies, or
compute payoff/EV. Its output is explicitly scoped to range compatibility and
chance; it is not turn–river strategy evidence. The remaining producer must
bind the native solver's strategy rows, history and per-combo reaches to these
transitions before an economic composition can be evaluated.

## Research export contract

`research/strategy_generalization/turn_policy_export_contract.py` implements a
validator prototype for `pe-plo4-turn-policy-export/v1`. It does not construct
policy probabilities or modify a production ABI. A future native producer
must provide:

- one four-card board and explicit pot, contributions, stacks, first actor,
  and tree identity;
- both weighted ranges in their declared order and matching range hashes;
- legal decision nodes with stable ordered action descriptors;
- complete per-combo action probabilities for each acting seat, normalized at
  every node;
- a frozen policy hash, canonical export hash, and explicit conditional legal
  river chance semantics.

The validator rejects heuristic producers, incomplete combo coverage, swapped
range order, malformed board cards, duplicate physical combos, missing
compatible positive joint mass, duplicate actions, policy rows that differ
from the declared tree-action list, invalid probabilities, unsupported chance
semantics, and stale export hashes. Every seat field (node actor, declared
actor, `first_to_act`) must be the integer 0 or 1; `0.0` and `false` are
rejected. The declared `turn/root` actor must match `first_to_act`. Range and
policy hashes are recomputed from
canonical content; `1` and `1.0` have the same weight identity and card
permutations have the same physical-hand identity. Weight identities preserve
all decimal digits. A tree hash binds the
in-document node/action declarations, but those declarations are not compared
with an independently trusted native tree artifact.

No native producer or trusted native tree/policy artifacts currently exist.
The accepted input status is `unverified_native_claim`, and the returned
validation object explicitly reports `provenance_status: UNVERIFIED`. The
validator therefore checks structural integrity and internal hash bindings;
it does not certify solver origin, actual tree legality, iteration/averaging
mode, or strategic correctness. A native producer must bind the export to
trusted solver artifacts and implement a full turn-to-river tree that
preserves history and exact reaches before this contract can support a
solver-derived composition result.
