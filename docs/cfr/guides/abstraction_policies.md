# Versioned Abstraction Policies

The solver domain exposes abstraction through the existing
`pe_abstraction_ops_t` port. The adapter delegates hand-strength clustering to
the strength bucketing engine and board texture IDs to the board texture
engine. Policy selection and artifact provenance live in that adapter; this
guide does not introduce a second solver-facing abstraction interface.

## Stable policy IDs

`pe_abstraction_policy_id_t` values are persisted in artifacts. Existing value
`PE_ABSTRACTION_POLICY_STRENGTH_TEXTURE` remains `0`; new policies must append
IDs and must not renumber existing ones. Query a descriptor with
`pe_abstraction_policy_descriptor()` before selecting a policy. Descriptors
declare the schema, supported streets and decks, whether the policy is
implemented, whether it is lossy, its rule and private-card-count masks, and
whether same-variant multi-street and cross-variant mappings are supported.

| Policy | Implemented | Behavior |
| --- | --- | --- |
| `STRENGTH_TEXTURE` | Yes | Existing EHS/EHS2 strength buckets plus the selected board texture filter. |
| `NONE` | Yes | Exact identity buckets for the supplied, complete hand universe. Hands are sorted by mask; an unlisted hand is rejected. |
| `STRENGTH_EHS_EHS2` | Yes | Existing EHS/EHS2 strength buckets, with no texture component. |
| `LOSSLESS_SUIT` | Yes | Exact suit-orbit buckets under permutations that leave the training board unchanged. It preserves the board context and is marked lossless. |

Strength policies accept the standard deck with high-hand rules and two or
four hole cards. Lossless suit policies also accept five and six hole cards.
Both support flop, turn, and river boards. The
identity policy accepts valid card masks in a deck declared by the evaluation
context, including larger private hands when that context permits them. All
policies are trained for one exact postflop board. Lookup rejects a different
board, deck, rule set, hole-card count, or street. Strength abstraction for
PLO5/PLO6, lowball abstraction, custom card/board/action abstraction, and
cross-variant lifting are not declared as supported by this adapter. Suit canonicalization is constrained to suit
permutations that preserve the exact training board, so it never merges hands
across different board states.

The identity and suit policies support PLO5 and PLO6 hand masks. The
street-plan test checks their per-hand crosswalks on nested flop, turn and
river boards and verifies that strength policies reject those widths. This
test does not certify PLO5/6 strength clustering or strategy quality.

## Per-hand multi-street mapping

`pe_abstraction_lift_hands()` pairs each supplied private hand's source bucket
with its target bucket. The source board must be a strict subset of the target
board, and both models must use the same deck and private-card count. Rules
must also match unless both models use `NONE`: exact-identity buckets are
independent of hand-ranking rules, so those models can crosswalk hands across
rule variants. This maps bucket IDs only; it does not transfer strategies or
claim that the games have equivalent payoffs.
The function rejects hands blocked by either board and writes both output
arrays only after every hand maps successfully. Identity models also require
each hand to appear in their trained universe.

This is a deterministic per-hand crosswalk. A source bucket may map to several
target buckets, so the API does not collapse that split into a single target
bucket or claim strategy equivalence. Callers retain the exact hands and can
aggregate or lift strategy values using their own range weights. Models with
different decks, private-card counts, or incompatible policy semantics remain
incompatible and are rejected.

`pe_abstraction_lift_strategy()` performs that weighted lift when both games
use the same ordered action set. It reads one normalized probability row per
source bucket, weights each hand by its supplied reach, and averages rows that
land in the same target bucket. Callers can mark absent source rows; a missing
row used by a positive-weight hand rejects the lift. Target buckets with no
positive reach are reported with zero weight and a zero output row, never a
uniform substitute. This API does not translate actions, prove tree
equivalence, or certify an original-game best response; callers must establish
those game-level conditions separately.

Use `pe_abstraction_lift_strategy_checked()` when transferring between
independently constructed action lists. Supply unique stable IDs in each
list's column order, including the action size and sizing convention in each
identity. The checked call rejects reordered or duplicate IDs and differing
evaluation rules before writing outputs. It does not reorder columns or
establish equivalence of betting trees, ranges, or payoffs. Cross-rule
identity hand mapping remains available through `pe_abstraction_lift_hands()`.
The original strategy lift remains available for callers that already verify
the ordered action set.

For the supported fixed-size PLO4 river tree, the engine adapter
`pe_abstraction_plo4_river_certify()` connects bucket rows directly to the
existing `pe_plo4_cert_evaluate()` lane. It checks that model provenance
matches the exact board and `EvalContext`, expands each concrete combo through
the model's bucket lookup, then measures policy value and both independent
original-game best responses on the declared weighted ranges. A missing row
for any range combo is rejected. The result carries the evaluator's exact or
not-certified verdict and convergence status; this does not claim coverage of
other bet trees, streets, or game variants.

The same result also includes `abstract_br_value`, `abstract_br_gap`,
`abstract_nashconv`, and `abstract_exploitability`. These diagnostics use the
same vector best-response engine with response actions tied across combos in
the same model bucket at each information set. The original-game BR remains
independent and per-combo. `abstract_br_converged` reports whether the
restricted response fixed point converged. The difference from original-game
exploitability is not a certified non-negative abstraction-error bound.

Hand-feature buckets from the PLO hand-feature API are analysis data. They do
not select or replace a solver abstraction policy.

## Migration

Existing callers that zero-initialize `pe_abstraction_config_t` keep policy
ID `0` (`STRENGTH_TEXTURE`) without a new setting. To choose a policy, set the
typed ID in the extended training call; the existing config and ops-table
layouts remain unchanged:

```c
pe_abstraction_config_t config = {0};
pe_abstraction_train_with_policy(&model, ctx, board, hands, hand_count,
                                 &config, PE_ABSTRACTION_POLICY_LOSSLESS_SUIT);
```

To use an explicitly selected model in the multiway postflop solver, pass it
through the existing `mpf_config_t.abstraction_model` field. A positive
`strength_buckets_per_street` is needed only when the adapter should train its
default strength model automatically; a supplied policy model is used even
when that field is zero. The solver borrows the supplied model for the game's
lifetime, so keep it alive through `mpf_state_cleanup()`.

Do not pass a partially initialized config. Raw `.pe_sbk` artifacts remain
readable; their unavailable provenance is exposed through
`pe_abstraction_model_info()`.

## Model metadata and artifacts

`pe_abstraction_model_info()` reports the schema version, stable policy ID,
deck and rules, training board, private-card count and hand count, bucket count
and distribution, street mask, texture filter, effective strength parameters,
training seed, preprocessing time, resident and serialized model bytes,
current assignment cache usage/capacity, policy lossiness, and provenance
availability. Call
`pe_abstraction_bucket_distribution()` to query the required histogram length
and copy the per-bucket counts.

The deterministic FNV-1a 64-bit fingerprint covers policy and game metadata,
effective parameters, bucket mapping, bucket distribution, and strength
centroids. Versioned loading recomputes it from the decoded model. It detects
inconsistent artifacts but is not a cryptographic signature. Resident memory
reports allocation sizes owned by the model and strength table; it excludes
allocator bookkeeping and is not a peak-training-memory estimate.
Cache metrics are a live snapshot; callers must synchronize with concurrent
bucket lookups when reading them.

New saves use the version 3 `PEABS001` container. The model-info schema is
version 3 and includes the private-card count. The container records the policy,
training context, preprocessing time, and bucket distribution, and checks the
serialized engine payload and mappings before loading. Cache data is
intentionally not serialized; a loaded table starts with a cold assignment
cache. Versioned loads reject unknown or unimplemented policy IDs and
inconsistent policy metadata. Existing raw
`.pe_sbk` files remain loadable as legacy strength-only models; their missing
deck/rules/training provenance is reported as unavailable.

The port does not implement arbitrary card/board/action combinations.
Unsupported combinations are rejected by the plan resolver. Cross-variant
mapping and strategy lifting remain subject to the restrictions documented
by their respective APIs.

## Training memory estimates

Call `pe_abstraction_estimate_training` before training an explicit hand list.
It returns upper bounds in bytes for the requested heap payload of the model
and its training allocations. Strength training includes feature vectors,
assignments, centroids and remapping work. Identity and suit policies use
the input hand count as an upper bound on the number of buckets.

The estimate excludes allocator overhead, stack space, caller-owned input,
evaluator and C library internals and the cache populated by later lookups. It is not a
process RSS bound. Policy, board, context and individual hand validity still
need validation during training. Invalid shapes leave the output unchanged.
After training, `pe_abstraction_model_info` reports resident payload and cache
usage separately.

## Independent plans by street

Use `pe_abstraction_train_streets()` to train selected flop, turn and river
models with independent existing plans and strength parameters. Supply
three specs indexed by street and a mask of the selected streets. Boards
must be nested and the private-card count must agree. Each selected model
can be saved, loaded and inspected through the existing abstraction port.
The caller owns successful outputs and destroys them through that port.
On failure the function destroys partial results and returns empty slots.

This helper preserves the game and exact action tree. It supports the
existing identity, suit-orbit and strength/texture plan combinations.
It does not train a joint model or make policies equivalent across streets.
Use the existing hand and strategy lifting APIs when comparing mappings.

## Seat-weighted policy sweep

Run `pe-abstraction-policy-tradeoff --sweep` to compare identity,
the suit-orbit and strength policies on the fixed weighted PLO4 river
fixture. The strength sweep uses 2, 4, 8 and 16 buckets and three training
seeds. The JSON Lines output includes model and policy-table bytes,
preprocessing time, fingerprints, bucket distributions and original-game
exploitability. The checked-in result is
`benchmarks/baseline/pe_abstraction_policy_sweep.jsonl`.

The input is a deterministic synthetic per-hand policy, projected into
each seat's buckets with that seat's combo prior. Rows with no combo in
that seat's declared range are counted as unused. The experiment measures
policy projection, not the quality of a trained CFR strategy. A suit
mapping can change this synthetic policy when its input is not suit
invariant. The model's `lossy` field describes its mapping. The separate
`projection_lossless` field checks the maximum per-hand policy probability
error against 1e-12. The suit row fails that check on this fixture.

The sweep records model reload time and `solve_nanoseconds` for the
original-game best-response evaluation. It does not train a CFR strategy.
The EHS strength rows vary cards with exact actions, and the texture rows
also vary the board mapping. Action-only abstraction is unsupported by
the current port. The single board does not measure texture merging across
boards. The PLO5/6 mapping-only measurement is described below. Turn and PLO5/6
original-game certification remain outstanding.
The results do not establish a general abstraction-error bound.

## PLO5 and PLO6 suit orbits

The suit-orbit policy supports two-, four-, five- and six-card hands on
standard high-only boards. It canonicalizes each private hand using only
permutations that leave the public board unchanged. Training, lookup and
model loading use the same mapping. PLO5/6 support does not enable the
strength-clustering policies for those games.

Suit-orbit equivalence is a property of the card representation. Using it as
a lossless game abstraction also requires the joint ranges, chance model,
payoffs, action tree and any locks to be invariant under the relevant suit
permutations. Asymmetric inputs can break that condition. Validate the lifted
strategy in the original game before relying on a game-level quality claim.

## PLO5/6 mapping measurements

Run `pe-abstraction-policy-tradeoff --wide-mapping` to measure identity
and suit-orbit models on 32 weighted hands per seat for PLO5 and PLO6.
The fixed river board contains clubs. The fixture pairs diamond/heart
swaps and gives them asymmetric weights. Each row reports model size,
fingerprint, preprocessing and load time, and cold/warm projection time.
Projection error is the absolute change in a synthetic binary action
probability, averaged with the seat hand weights. The maximum is reported
separately. Times include projection work and are machine dependent.

The [recorded output](../../../benchmarks/baseline/pe_abstraction_wide_mapping.jsonl)
shows 64 identity buckets and 32 suit buckets for both widths. The synthetic
policy is not suit invariant, so the projection changes it. Original-game
BR is unavailable for these widths in this tool. The measurements do not
establish equilibrium quality or a game-level lossless abstraction.
