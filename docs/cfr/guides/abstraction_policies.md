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
identity policy accepts valid card masks in a deck declared by the evaluation context. All
policies are trained for one exact postflop board. Lookup rejects a different
board, deck, rule set, hole-card count, or street. PLO5/PLO6, lowball, custom
card/board/action abstraction, and cross-street lifting are not declared as
supported by this adapter. Suit canonicalization is constrained to suit
permutations that preserve the exact training board, so it never merges hands
across different board states.

Hand-feature buckets from the PLO hand-feature API are analysis data. They do
not select or replace a solver abstraction policy.

## Model metadata and artifacts

`pe_abstraction_model_info()` reports the schema version, stable policy ID,
deck and rules, training board and hand count, bucket count, street mask,
texture filter, training seed, policy lossiness, provenance availability, and a deterministic
FNV-1a 64-bit model fingerprint. The fingerprint identifies the selected
policy, training parameters, board/rules/deck, and training hand masks; it is
not a cryptographic signature.

New saves use the version 2 `PEABS001` container. It records the policy and
training context and checks the serialized engine payload plus identity map
for accidental corruption before loading. Versioned loads reject unknown or
unimplemented policy IDs and inconsistent policy metadata. Existing raw
`.pe_sbk` files remain loadable as legacy strength-only models; their missing
deck/rules/training provenance is reported as unavailable.

The current port does not estimate peak training memory, expose cache state,
or report preprocessing time and bucket distributions. Those diagnostics and
additional abstractions require engine-level measurement/mapping contracts;
the adapter deliberately does not advertise unsupported values as if they
were measured.
