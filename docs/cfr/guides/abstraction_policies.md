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
implemented, and whether it is lossy.

| Policy | Implemented | Behavior |
| --- | --- | --- |
| `STRENGTH_TEXTURE` | Yes | Existing EHS/EHS2 strength buckets plus the selected board texture filter. |
| `NONE` | Yes | Exact identity buckets for the supplied, complete hand universe. Hands are sorted by mask; an unlisted hand is rejected. |
| `STRENGTH_EHS_EHS2` | Yes | Existing EHS/EHS2 strength buckets, with no texture component. |
| `LOSSLESS_SUIT` | Yes | Exact suit-orbit buckets under permutations that leave the training board unchanged. It preserves the board context and is marked lossless. |

Strength and lossless suit policies currently accept the standard deck with
high-hand rules, two or four hole cards, and flop, turn, or river boards. The
identity policy accepts valid card masks in a deck declared by the evaluation
context. All
policies are trained for one exact postflop board. Lookup rejects a different
board, deck, rule set, hole-card count, or street. PLO5/PLO6, lowball, custom
card/board/action abstraction, and cross-street lifting are not declared as
supported by this adapter. Suit canonicalization is constrained to suit
permutations that preserve the exact training board, so it never merges hands
across different board states.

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

Do not pass a partially initialized config. Raw `.pe_sbk` artifacts remain
readable; their unavailable provenance is exposed through
`pe_abstraction_model_info()`.

## Model metadata and artifacts

`pe_abstraction_model_info()` reports the schema version, stable policy ID,
deck and rules, training board and hand count, bucket count and distribution,
street mask, texture filter, effective strength parameters, training seed,
preprocessing time, resident and serialized model bytes, current assignment
cache usage/capacity, policy lossiness, and provenance availability. Call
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

New saves use the version 3 `PEABS001` container. It records the policy,
training context, preprocessing time, and bucket distribution, and checks the
serialized engine payload and mappings before loading. Cache data is
intentionally not serialized; a loaded table starts with a cold assignment
cache. Versioned loads reject unknown or unimplemented policy IDs and
inconsistent policy metadata. Existing raw
`.pe_sbk` files remain loadable as legacy strength-only models; their missing
deck/rules/training provenance is reported as unavailable.

The current port does not estimate peak training memory, implement cross-
variant lifting, or provide configurable card/board/action abstractions.
Those lanes remain unsupported and are rejected or absent from the capability
descriptors.
