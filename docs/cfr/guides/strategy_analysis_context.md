# Strategy analysis snapshots and action semantics

Issue #455 starts by making `pe-solution-report` fail closed when it cannot
identify a decision's action vocabulary. The report remains a tool-layer
adapter and delegates context comparison and action-vocabulary semantics to
the versioned solver-domain API. The new API is additive; existing layouts and
serialized artifacts are unchanged.

## Native `.pe_sol` metadata

The legacy metadata CSV remains readable:

```text
key,street,board,weight[,flop,runout,actions,context_id,policy_hash,tree_hash]
```

`actions` is an ordered `|`-separated list of explicit canonical descriptors,
one per stored probability, for example `fold|call|raise_to:6bb`. The report
validates its length and uniqueness, accepts only simple descriptor characters,
delegates validation and canonical ordering to the solver domain, and moves
each probability to the matching canonical slot. Supported descriptors include
`fold`, `check`, `call`, `all_in`, and sized bet/raise actions with explicit
chips, big-blind, or pot units. Rows with different action vocabularies never
aggregate. Invalid or underspecified explicit metadata is rejected.

`context_id` is an externally supplied immutable identity for the full
decision context. `policy_hash` and `tree_hash` identify the frozen policy and
canonical game tree. These values participate in the grouping key and are
preserved in JSON. The report cannot reconstruct or verify the full identity
from `.pe_sol` alone. Without a context ID, the report isolates each infoset by
its key; without action descriptors, it also marks action semantics unknown.
It never interprets missing metadata as a verified board-level context.

Invalid weights are rejected. A native row with no metadata receives the
legacy unit weight only with `weight_source: unit_fallback_unverified`. Native
`.pe_sol` snapshots contain strategy probabilities, not conditional action EVs;
the report states `conditional_action_ev_available: false`.

The output schema is `pe-solution-report/v3`. Existing v2 report files are
unchanged and remain readable. JSON action frequencies use the same order as
`action_descriptors`; when descriptors are absent, they are positional and
`action_semantics_known` is false. Coverage reports expected, available, and
missing strategy rows separately.

## Monker adapter scope

Monker strategies are read through the existing strict `pe_monker_strategy`
domain adapter. It validates that decision nodes and stored slots align and
renormalizes the quantized action bytes. The report queries one representative
hand per canonical Monker class. A class whose stored bytes are all zero is
reported as a missing strategy row and excluded; the adapter's compatibility
uniform fallback is never treated as imported policy. The report has a hard
five-million-class-row budget and fails instead of producing a partial result.

Each specified class currently carries unit weight. The JSON labels this as
`monker_hand_class_unit_weight_unverified`; it is not a combo count, range
reach, or observed population weight. The `.mkr` source still does not expose
per-action EV or a verified reach for this report, and representative hands do
not establish concrete-combo coverage.

## Remaining work for #455

The complete versioned context object still needs game/rules/payoff details,
actor and ordered history, commitments/stacks, range and chance provenance,
and immutable source hashes. The `.pe_sol` format does not carry those fields,
so producers need a versioned sidecar contract. The native solver strategy
view, context compatibility rules, action-count ceilings, conditional-EV
provenance and Hold'em/PLO bounded-memory coverage also need a full audit before
#455 can close.

The solver domain now exposes `pe_strategy_context_v1_t` for the immutable
identity fields and `pe_strategy_context_v1_compare` for exact, explicitly
mapped, incompatible, and unknown outcomes. Context references must be
SHA-256-shaped; this verifies encoding, not the external artifacts themselves.
