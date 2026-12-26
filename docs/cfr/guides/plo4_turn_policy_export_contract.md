# PLO4 turn policy export boundary

## Native producer milestone

`pe-plo4-lane-a` accepts a four-card turn board for a solve, but its versioned
tree-manifest and frozen-profile path is a river-tree path. In
`tools/pe_plo4_lane_a.c`, `--frozen-strategy` requires tree mode, and tree mode
rejects boards with four cards. `cert_validate_weighted_ranges()` in
`src/solver/domain/plo4_certification.c` likewise requires a five-card board.

`pe-plo4-lane-a --turn-policy-export PATH` now exports the completed native
average policy for the supported fixed-bet turn state. It writes four actor /
facing-state rows: each seat's root check/bet policy and its fold/call policy
when facing the opponent's bet. Rows contain per-combo action probabilities
bound to ordered range hashes and combo masks. The output also records board,
pot, contributions, stacks, first actor, river chance semantics, solver seed,
iteration budget, and final progress. Each combo row also has a `present`
boolean: false identifies a declared combo with no solver strategy mass at
that decision, whose normalized fallback probabilities are not learned policy.

This is a real solver export, not a heuristic or range-profile adapter. Its
scope is deliberately bounded: one turn betting round, one configured bet
size, fixed check/bet/fold/call actions, with showdown values averaged over
legal rivers. Infoset keys encode actor and whether a bet is faced; they do not
preserve a multi-street action history. It is not a multi-size tree, a full
turn-to-river strategy composition, or a native certificate export. The
solver's convergence state is recorded separately from policy rows.

Reproduce the checked-in sample with:

```sh
cmake --preset release -B build-native-turn
cmake --build build-native-turn --target pe-plo4-lane-a -j 8
./build-native-turn/tools/pe-plo4-lane-a --board Ac8s6d4h --combos 32 --iterations 5 --exploitability-interval 1 --seed 9201 --turn-policy-export /tmp/turn-policy.json --output /tmp/turn-report.json
```

The export is written to a same-directory temporary file and atomically
published only after a successful solve and report write. Failed runs leave an
existing export untouched.

The original v1 sample remains preserved at
`research/strategy_generalization/results/native-turn-average-policy-demo-v1.json`
as historical evidence. Its manifest and range arrays sorted combo masks, but
the policy rows still followed the solver's sampled range order. For seed
9201, source combo index 0 is mask `0x0001000008000600`, which is canonical
manifest index 19. The old row index therefore cannot be joined to the old
manifest combo index.

The corrected v2 sample is
`research/strategy_generalization/results/native-turn-average-policy-demo-v2.json`.
The exporter now records an explicit canonical-index-to-solver-index
permutation and applies it to every action probability. `combo_policy_rows[i]`
therefore aligns with `ranges[actor].combos[i]` in ascending numeric mask
order. The adjacent v2 manifest records the native binary and export hashes,
the exact command, and the seed-9201 index regression. The five-iteration
sample is still explicitly nonconverged; this ordering correction does not
claim turn-to-river composition or convergence.

The exported solver profile is not an equilibrium. The sample command reports a
NashConv of 6.90 chips (exploitability 3.45 chips) and `target_reached: false`,
and the export itself records no NashConv. The report's `guarantee: nash` field
names the kind of certificate, not the quality of the profile. The PLO4 river
lane is also known not to converge to equilibrium with non-unit range weights;
whether the turn game is affected has not been assessed.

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

The independent chance foundation remains a separate range-compatibility
check. The native producer binds policy rows to the same legal-river chance
semantics within its one-round turn game, but does not produce a multi-street
composition report or economic comparison.

## Bounded validation and composition

New native exports include `combo_order_contract=canonical_numeric_mask_index/v1`.
`native_turn_policy_adapter.adapt_native_turn_policy` verifies the ordered
physical masks and native range hashes, checks all four fixed-bet decisions,
and translates the rows to the research contract. It rejects missing strategy
rows and legacy exports without the ordering marker. The returned document
binds the source export hash and remains `UNVERIFIED` for provenance. Its tree
declarations follow the fixed-bet specification and have no independent native
tree attestation.

The adapter limits the Cartesian product to 4,096 pairs, matching the chance
enumerator. The native integration test composes the turn action probabilities
with pair-conditional legal rivers and evaluates terminal high hands using the
independent two-hole/three-board Python oracle. The native export has no river
betting policy and no root EV certificate. This test establishes bounded
one-round showdown evaluation, with no claim of multi-street support or
equilibrium convergence.

The C API provides `pe_plo4_cert_solve_observed_turn_strategy` as a separate
opt-in entry point. The existing observer structure retains its layout. The
callback receives borrowed action-major buffers for the duration of the call
and can abort by returning nonzero. Temporary output is created exclusively,
so a pre-existing temporary file or symlink causes failure. Identical report
and export paths are rejected.

## Research export contract

`research/strategy_generalization/turn_policy_export_contract.py` remains a
validator prototype for the broader `pe-plo4-turn-policy-export/v1` format.
The native bounded milestone emits the separate
`pe-plo4-turn-average-policy-rows/v1` format and does construct probabilities
by reading `pe_solver_strategy_key_at()` and `pe_solver_strategy()` from the
completed solver. The broader contract still requires:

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

No trusted native tree or policy artifacts exist for this broader contract.
The accepted input status is `unverified_native_claim`, and the returned
validation object explicitly reports `provenance_status: UNVERIFIED`. The
validator therefore checks structural integrity and internal hash bindings;
it does not certify solver origin, actual tree legality, iteration/averaging
mode, or strategic correctness. The bounded producer does not claim conformance
to the broader contract because its action histories, multi-size nodes, and
turn-to-river continuation are unsupported.
