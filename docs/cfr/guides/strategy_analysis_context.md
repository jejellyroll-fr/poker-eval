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
`fold`, `check`, `call`, `all_in_call`, sized bet/raise actions with explicit
chips, big-blind, or pot units, and sized all-in bets/raises with an explicit
`reopens` or `no_reopen` suffix. Rows with different action vocabularies never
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
the report states `conditional_action_ev_available: false`. A CSV weight is
labelled `metadata_weight_unverified`; the metadata format supplies a number but
does not prove that it is positive reach under a named definition.

New `.pe_sol` files preserve an average-policy row with no mass as all-zero
quantized values. `pe_sol_mmap_get_strategy_with_presence` marks that row
unavailable, allowing strict reports to count it as missing; the legacy strategy
getter still returns its documented uniform fallback for compatibility. Older
files may already have encoded a zero-mass row as uniform, so their original
strategy presence cannot be recovered from the file alone.

The output schema is `pe-solution-report/v5`. Existing v2/v3/v4 report files are
unchanged and remain readable. JSON action frequencies use the same order as
`action_descriptors`; when descriptors are absent, they are positional and
`action_semantics_known` is false. Coverage reports expected, available, and
missing strategy rows separately. A supplied complete context is preserved as
`decision_context`, including its scalar context fields and source hashes. The
report also computes SHA-256 over each input artifact (`.pe_sol`, or both the
Monker tree and `.mkr`) and emits those digests under `source_artifacts`. The
optional `--source-sha256`, `--tree-sha256`, and `--mkr-sha256` flags assert
expected digests; a mismatch fails before report generation. The report marks
digests as `computed` or `verified_expected`.

## Native abstraction-row export and weighted summary

`pe-solution-report` can stream the rows for one complete context through the
solver-domain analysis contract and write versioned JSON Lines:

```sh
pe-solution-report --solution frozen.pe_sol --metadata metadata.csv \
  --contexts contexts.csv --analysis-context sha256:... \
  --analysis-jsonl analysis-rows.jsonl
```

The selected context must resolve for every matching metadata row, with the
same policy/tree references and a complete, unambiguous canonical action
vocabulary. Metadata rows for the selected context must match the source rows;
missing strategy rows, inconsistent vocabularies, incomplete contexts and
budget overflow fail the export. Rows are pulled in batches bounded by the
domain API (at most 1,024), without allocating a row per combo. Each JSONL row
contains the full context, source artifact digest, infoset key, canonical
action descriptors and probabilities, plus an explicit context-verification
status. If `--context-artifacts` is supplied, every row also carries the
verified manifest digest; otherwise it says `complete_references_unverified`.
The accompanying `pe-solution-report/v9` JSON includes a `strategy_analysis`
summary from the solver-domain aggregator: reach-weighted action probability
mass and frequencies, zero/positive weight row counts, conditional EV coverage,
per-action weighted EV means, and complete-vector policy value, best-action
value and regret.

This is an abstraction-row adapter: the infoset key is not a concrete hand
mask. The native `.pe_sol` format does not supply reach weights or conditional
action EV. Without declared metadata weights, the report uses
`unit_fallback_unverified`; consumers must not treat that fallback as
observed reach or concrete-combo coverage.

The callback-driven `pe_preflop_betting` adapter can now expose an optional
deterministic chance port and frozen behavioral-policy lookup. This lets a
caller that can enumerate its declared deal space use the exact realization-
reach APIs through the same external-game port used by sampled solving. Both
chance callbacks are required together; outcome order and child construction
must be deterministic, and the outcomes must be equiprobable elementary
events for exact solver lanes. A weighted realization-reach call may attach
explicit probabilities, but those probabilities do not change best-response
semantics. The built-in range sampler remains sampled and is not promoted to
exact enumeration. The caller must still bind the resulting reach rows to the
same frozen strategy and complete context before using them in a report.

If the metadata `weight` column contains externally computed per-infoset
weights, `--analysis-weight-kind range_prior|realization_reach|counterfactual_reach`
streams those values and records the metadata file's SHA-256 as their
provenance. Their semantics are marked `caller_declared_unverified`: the
report verifies the exact bytes and context join, not how the caller computed
the weights. The default remains the explicit unverified unit fallback.

### Exact joint realization reach from a supplied game

`pe-solution-report --reach-game FILE` runs the exact domain traversal and
uses the resulting joint reach weights in both report aggregation and the
optional strategy-analysis JSONL. It requires `--solution`, `--metadata`,
`--contexts`, and `--context-artifacts`. The context artifact manifest must
verify every declared component. The solution digest, frozen policy/tree
hashes, range/chance provenance references, context identity, acting seat,
legal action count and ordered action descriptors are checked before
traversal. Reach is exact for the supplied manifest; the provenance hashes
verify the caller's references, not an independent reconstruction of the host
tree or chance model. Missing policy rows, incompatible contexts, unsupported
or malformed trees, and budget exhaustion fail closed.

The host supplies an explicit tab-separated `pe-external-game/v1` or `v2`
manifest. Version 1 keeps native infoset keys as `abstraction_key` hand IDs.
Version 2 additionally supplies one concrete private-card mask per decision
node and exports `concrete_mask` IDs. It is accepted only when every native
infoset key maps to the same concrete mask throughout the exact traversal; a
many-combo abstraction key is rejected rather than expanded or guessed.

Version 1:

```text
pe-external-game/v1
players=2
root=0
source_sha256=sha256:<64 hex digits for the .pe_sol bytes>
tree_sha256=sha256:<tree hash from the context sidecar>
range_provenance_sha256=sha256:<range provenance hash>
chance_provenance_sha256=sha256:<chance provenance hash>
nodes=3
node<TAB>0<TAB>decision<TAB>1<TAB>0<TAB>context-id<TAB>sha256:<context hash><TAB>fold|call<TAB>1,2
node<TAB>1<TAB>terminal
node<TAB>2<TAB>terminal
```

Version 2 adds `hand_card_count=2..6` before `nodes`, changes the first line to
`pe-external-game/v2`, and appends the canonical private-card bitmask to each
decision node:

```text
pe-external-game/v2
players=2
root=0
source_sha256=sha256:<64 hex digits for the .pe_sol bytes>
tree_sha256=sha256:<tree hash from the context sidecar>
range_provenance_sha256=sha256:<range provenance hash>
chance_provenance_sha256=sha256:<chance provenance hash>
hand_card_count=2
nodes=3
node<TAB>0<TAB>decision<TAB>1<TAB>0<TAB>context-id<TAB>sha256:<context hash><TAB>fold|call<TAB>1,2<TAB>0x0000000000000003
node<TAB>1<TAB>terminal
node<TAB>2<TAB>terminal
```

The mask uses the evaluator's canonical deck bit positions. The strategy
analysis stream validates its card count, deck bounds and disjointness from
the context board. Version 2 uses the per-state exact reach observer and
rejects an infoset key whose traversed states carry different masks. A
concrete output therefore makes no implicit abstraction expansion claim.

Replace `<TAB>` with literal tab characters. Nodes are listed in topological
order with sequential IDs, root 0, and each non-root node has one parent. A
decision node carries its native infoset key, acting seat, context ID, exact
decision-context hash, ordered source action descriptors and child IDs. A
chance node uses `node<TAB>ID<TAB>chance<TAB>p1|p2|...<TAB>child1,child2,...`;
its finite non-negative probabilities must sum to one. For version 1, the
supplied tree must contain every `.pe_sol` infoset exactly once in the
aggregated key space, including zero-reach infosets. Version 2 aggregates
repeated concrete histories by native key and requires their masks to agree.
Decision rows are bounded to 64 actions; chance
outcomes are bounded by the node and byte budgets.

The defaults are 64 MiB for manifest bytes, 100,000 nodes, 128 MiB for the
native strategy key index, and 30 seconds. Override them with
`--reach-max-bytes`, `--reach-max-nodes`, `--reach-max-index-bytes`, and
`--reach-max-time-ms`. The JSON report records the manifest digest, traversal
counts and `scope: reach_only`; this mode does not infer a poker tree, board,
range, or payoff from `.pe_sol`, and it does not calculate EV. Conditional EVs
remain available only from a separately supplied, matching
`--ev-evidence` artifact.

When `--ev-evidence` is also supplied, action EV rows are joined only when
their source digest, frozen context, frozen policy, legal-action digest and
semantic action order match. Matching EV vectors and optional standard errors
are included in the JSONL rows and reach-weighted summary. Missing EV rows
remain absent and reduce the separately reported EV coverage; zero-weight rows
still count toward row coverage but contribute no EV mass. `--ev-source`
additionally verifies the digest of the underlying EV source. The summary keeps
the declared weight kind and provenance hash, and labels caller-computed
weights unverified.

The legacy `pe-trainer-ev-evidence/v1` format remains bound to a native solution
through `solution_sha256`. Streamed analysis also accepts typed
`pe-strategy-ev-evidence/v2` rows with an explicit source artifact:

```text
pe-strategy-ev-evidence/v2
source_kind\tmonker_mkr
source_sha256\tsha256:...
units\tbb
ev_provenance_sha256\tsha256:...
ev_tolerance\t0.01
uncertainty_multiplier\t1.96
columns\trow\tinfoset_key\tdecision_context_hash\tfrozen_policy_hash\tlegal_actions_hash\taction_descriptors\tconditional_action_ev\taction_ev_standard_error
```

For `source_kind=monker_mkr`, the source digest must match the exact `.mkr`
bytes, and rows are keyed by Monker class index. Context, frozen policy,
legal-action hash, action count, and source-order descriptors must match the
selected sidecar and node. `--ev-source` separately verifies the EV producer's
source digest. This attaches caller-supplied conditional EV; the Monker adapter
does not calculate EV from the archive or infer unsupported action sizing.

## Complete context sidecar

`--contexts FILE` opts into the versioned context contract. The file begins
with the following schema marker and a fixed CSV header:

```text
schema,pe-strategy-context/v1
decision_context_hash,game_id,variant_id,deck_card_count,street_id,acting_seat,seat_count,board_card_count,board_mask,legal_action_count,canonical_game_hash,game_tree_hash,frozen_policy_hash,ordered_history_hash,seat_state_hash,pot_commitments_stacks_hash,rules_hash,payoff_hash,rake_hash,antes_hash,legal_actions_hash,range_provenance_hash,chance_provenance_hash
```

Each hash column must contain `sha256:` followed by 64 hex digits. The
`decision_context_hash` joins the row to `context_id` in the legacy metadata
CSV; its `game_tree_hash` and `frozen_policy_hash` must also match the metadata
row. `board_mask` accepts a C-style integer (decimal or `0x` hexadecimal) and
must contain exactly `board_card_count` set bits. The sidecar is bounded to
16,384 unique contexts. Metadata is capped at 262,144 infosets and indexed by
sorted key; duplicate keys are rejected. Supplying the sidecar requires
metadata for every strategy infoset; missing or inconsistent identities fail
closed. Monker reports are capped at five million class rows.

The named context-component hashes are caller-produced canonical references.
The domain validates their encoding and exact equality, but cannot verify that
a producer hashed the claimed game, policy, or state inputs by itself. Without
the optional artifact manifest, reports say `complete_references_unverified`;
a hash-shaped string is not a solver certificate. The separate
`source_artifacts` digests do verify the exact bytes of the files read by the
report tool.

For source-backed contexts, `pe-solution-report` can verify each component
reference against the exact bytes of a canonical source artifact. Supply
`--context-artifacts FILE` with `--contexts`; the strict TSV has one row for
each of the 13 component roles of every context:

```text
schema\tpe-strategy-context-artifacts/v1
decision_context_hash\trole\tartifact_path
sha256:...\tcanonical_game\tfixtures/game.json
sha256:...\tgame_tree\tfixtures/tree.json
sha256:...\tfrozen_policy\tfixtures/policy.pe_sol
...
```

Supported roles are `canonical_game`, `game_tree`, `frozen_policy`,
`ordered_history`, `seat_state`, `pot_commitments_stacks`, `rules`, `payoff`,
`rake`, `antes`, `legal_actions`, `range_provenance`, and `chance_provenance`.
Paths are read relative to the process working directory. Every context must
have exactly one file for every role. The report hashes each file and rejects
missing, duplicate, unknown, or mismatching rows. It also hashes the manifest
itself. These files must use the same canonical bytes that their context hash
references; verifying the byte digest does not prove that the claimed poker
semantics are correct.

Reports without this option retain schema `pe-solution-report/v5`. Reports
that include the verified manifest use `pe-solution-report/v6` and expose
`context_artifact_verification`; each covered group has
`context_identity_status: component_artifacts_verified`. The report still
does not derive the context ID from those component hashes, and it makes no
solver-quality or exploitability claim.

For native `.pe_sol` files, a report can also consume the trainer's strict
conditional-EV evidence sidecar:

```sh
pe-solution-report --solution frozen.pe_sol --metadata rows.csv \
  --contexts contexts.csv --ev-evidence frozen-ev.tsv \
  --ev-source conditional-ev-source.bin --json report.json
```

`--metadata` and `--contexts` must identify every included infoset; evidence
may cover a subset and the report marks that coverage as partial. The loader
binds the evidence to the exact `.pe_sol` digest; when
`--ev-source` is supplied, it also verifies the declared EV provenance digest
against those source bytes. Before attaching EVs to probabilities, the report
checks the context hash, frozen-policy hash, legal-action hash, action count,
and source action order. Mismatches and evidence rows for unknown solution
keys fail closed. Reports with this input use schema v8 and distinguish full
from partial evidence coverage. Local policy EV and local regret are averaged
once per infoset with evidence; they do not use metadata weights as reach and
do not imply a global best-response or equilibrium guarantee. Without
`--ev-source`, provenance remains labeled unverified. The report records the
SHA-256 of the evidence TSV alongside the solution digest.

## Monker adapter scope

Monker strategies are read through the existing strict `pe_monker_strategy`
domain adapter (decoder version 2). It validates that decision nodes and
stored slots align, decodes stored `storedstrategyN` rows as signed half-point
bytes (`q = round(200 f) - 100`, steps `q + 100` in 0..200), and reverses the
solver action order into the tree's child order. A present row's steps land
within `action_count // 2` half-points of 200 and are renormalised over their
sum; invalid bytes or malformed sums fail closed. A row whose steps are all
zero (stored bytes all 156) is absent: the report counts it as a missing
strategy row and excludes it; the compatibility uniform fallback is never
treated as imported policy. All-zero stored bytes (0/0) decode to a specified
50/50 row for two actions and are invalid for three actions because their step
sum is 300. Hand classes use the solver numbering (suit patterns 1111, 211,
22, 31, 4; anchors 2s2h2c2d = 0, AsAhAcAd = 1819, AhKs4h3s = 10357,
JsQsKsAs = 16431). The report has a hard five-million-class-row budget and
fails instead of producing a partial result.

Strict report and analysis lanes require `.mkr` metadata version 20109 and
tree signatures 33487 or 33488; unknown or stale versions and later tree
signatures fail closed. `pe-solution-report/v7` includes per-class source-row
encoding provenance: whether the row was byte-quantized or absent, the count
of each kind, `decoder_version` (2), the decoding rule
(`signed_half_points_reversed_child_order`), and min/max/mean decoded
half-point step sums. Each action's quantization error is at most 0.0025
probability (half a half-point, 1/400) before renormalisation. Source action
labels are included in source order and explicitly marked
`source_encoding_only`; they do not establish canonical poker semantics such
as raise-to amounts or all-in behavior. Native reports retain their existing
v5/v6 schemas.

### Verification and migration

The signed half-point layout, reversed action axis and solver class numbering
were characterized and checked in PreflopAdvisor against an authorized
same-run MonkerSolver 2.1.9 save/export pair: 460,096 storage-save frequencies
compared, 0 differing, largest difference 0 at 1/400 tolerance, plus 4,732
calculation-save frequencies with largest difference 0.00048 (the private
files stay out of this repository). The C fixtures here are synthetic and
rediscoverable in CI: 2- and 3-action rows, all-zero bytes, absent rows and
invalid values. A private same-run differential pair was not rerun in this
repository.

An optional real-file differential harness is available for a caller-owned
pair. Set `POKER_MONKER_TREE` to the `.tree` file, `POKER_MONKER_MKR` to the
storage `.mkr` save, and `PREFLOP_ADVISOR_ROOT` to a PreflopAdvisor checkout
containing the `preflop_advisor` package, then run:

```sh
ctest --test-dir build -R pe_monker_preflop_advisor_differential --output-on-failure
```

The test compares every present row of the tree's street against
PreflopAdvisor's frequencies, checks absent rows and exact decoded half-point
steps, and reports the compared count and maximum difference. It skips with
CTest's skip status when any variable or named path is absent. No private
file is stored in this repository.

Artifacts derived with the earlier decoder (unsigned bytes over 256, direct
class index storage, no action reversal, or missing `decoder_version`) are
stale: discard and recompute them from the original `.tree`/`.mkr` files.
Their hand-class keys and per-class probabilities refer to the old numbering
and decoding.

Monker-derived reports carry `decoder_version: 2` in each group's
`row_encoding_provenance`, and Monker analysis streams carry it in the
`strategy_analysis` summary and in every JSONL row. The strategy-knowledge
adapter (`research/strategy_knowledge/adapter.py`) rejects any Monker-derived
report, summary or analysis row that lacks `decoder_version: 2`, with an
error naming `decoder_version: 2`; stale or hand-edited outputs must be
recomputed from the original `.tree`/`.mkr` pair. Native non-Monker reports
are unchanged and do not require the field.

Each specified class currently carries unit weight. The JSON labels this as
`monker_hand_class_unit_weight_unverified`; it is not a combo count, range
reach, or observed population weight. The `.mkr` source does not expose a
verified reach, and representative hands do not establish concrete-combo
coverage.

A single Monker decision node can also be streamed through the analysis-row
contract when a complete metadata/context sidecar binds the exact tree and
`.mkr` hashes:

```sh
pe-solution-report --monker-tree frozen.tree --monker-mkr frozen.mkr \
  --metadata monker-metadata.csv --contexts contexts.csv \
  --analysis-context sha256:... --analysis-jsonl analysis-rows.jsonl
```

For the selected context, metadata keys must cover every Monker class index
exactly once, and the sidecar action order must resolve to one unambiguous tree
node. Folds, calls/checks and explicitly sized all-in raises can be bound to
canonical context descriptors. Ordinary Monker bet sizes remain unsupported
because the source does not establish raise-to versus raise-by semantics. Any
unspecified class row rejects the entire export before output is written. Each
successful row uses the class index as an `abstraction_key`, records
`source_row_encoding: byte_quantized` and carries an explicit unverified unit
fallback weight. Conditional EV can be attached only through a matching typed
v2 evidence sidecar; missing rows remain unavailable and are reflected in
coverage. This lane does not infer concrete combos, range reach, or EVs from
the archive.

## Downstream scoring eligibility

`pe_strategy_analysis_eligibility_v1` classifies one frozen decision context
for four independent capabilities: display, weighted aggregation, economic
grading and full-tree navigation. The input carries the complete context,
hand mapping, weight kind, EV kind, canonical-action flag, context-artifact
verification status, action-mapping support, Monker source/decoder provenance,
EV units and provenance status, full-tree transition verification and row
coverage. The result is a capability bitmask and a refusal-reason bitmask. A
missing or unverified input is never inferred from a game fingerprint, a
library fallback or a class key.

| Capability | Requirements beyond the previous row in the list |
|---|---|
| `display` | Complete decision context, canonical ordered legal actions, supported action mapping, all expected rows read |
| `weighted_aggregation` | Declared non-fallback weight kind and positive reach mass |
| `economic_grading` | Concrete hand identity, verified context artifacts, complete conditional action EV and uncertainty coverage over every row, verified EV units and provenance, verified Monker decoder provenance when applicable |
| `full_tree_navigation` | Concrete hand identity, verified context artifacts, verified state transitions and verified Monker decoder provenance when applicable |

Refusal reasons are versioned bit values exposed as snake_case strings in JSON:
`incomplete_context`, `context_artifacts_unverified`, `incomplete_rows`,
`actions_not_canonical`, `unsupported_action_mapping`, `abstraction_only`,
`unverified_weights`, `no_positive_reach`, `conditional_ev_unavailable`,
`partial_conditional_ev`, `ev_uncertainty_incomplete`,
`monker_provenance_unverified`, `ev_units_or_provenance_unverified` and
`full_tree_transitions_unverified`. A capability is reported as false when any
required property is missing or unverified; the reasons explain why without
turning a missing value into zero.

`pe-solution-report` emits the object under `strategy_analysis.eligibility`
and in every `pe-strategy-analysis-row/v1` JSONL row with schema
`pe-strategy-analysis-eligibility/v1`:

```json
{"schema":"pe-strategy-analysis-eligibility/v1",
 "display":true,"weighted_aggregation":true,
 "economic_grading":false,"full_tree_navigation":false,
 "refusal_reasons":["partial_conditional_ev",
                    "full_tree_transitions_unverified"]}
```

This separates presentation of frequencies from economic grading and from
navigation. For example, native abstraction rows and Monker class rows stay
displayable with their provenance while economic grading remains refused:
Monker class-unit weights are never interpreted as reach, ordinary raise
sizing stays unsupported, and partial EV coverage or swapped action mappings
cannot silently produce a grade. Monker-derived rows additionally require the
verified decoder version 2 from #658; missing or stale decoder provenance is
reported as `monker_provenance_unverified`.

The versioned examples are `tests/fixtures/strategy_analysis_eligibility_v1.json`
(`pe-strategy-analysis-eligibility-examples/v1`). They cover a concrete native
PLO4 decision, a frequency-only row, an abstraction key, an unsupported mapping,
an estimated action-value vector, partial EV coverage, an unverified Monker
decoder and a fully verified concrete decision. The examples reuse
`pe-strategy-analysis-row/v1` and need no GUI or external checkout. CTest
`pe_strategy_analysis_eligibility_examples` checks them against an independent
reference implementation of the rules above; `test_pe_strategy_analysis.c`
checks the C API and `pe_solution_report_semantic_actions` checks the emitted
CLI objects and refusal paths.

## Remaining work for #455

The context sidecar and domain contract represent game/rules/payoff details,
actor and ordered history, commitments/stacks, range and chance provenance,
and source hash references. The `.pe_sol` format still does not carry these
fields, so its report requires a sidecar. With `--context-artifacts`, the tool
can verify component digests against exact supplied canonical source files;
without that manifest those references remain unverified. These byte checks
do not establish that the producer's game semantics are correct. Native
`.pe_sol` rows default to abstraction keys. A host-supplied
`pe-external-game/v2` manifest can bind concrete masks and exact realization
reach to those rows when each native key maps to one mask; conflicting masks
fail closed. The `.pe_sol` file alone does not carry those identities.
Conditional action EV still comes from a separate matching evidence sidecar.
Monker reports remain representative class rows with unverified unit weights.
A bounded analysis-row stream supports one uniquely mapped node when every
class row is present; a typed v2 evidence sidecar can attach matching
conditional EV. Concrete identity, verified reach, and ordinary raise sizing
remain unsupported.

The optional `--ev-evidence` input adds context-matched per-infoset
conditional EVs to native reports when a producer has already created the
trainer sidecar. It does not generate those EVs or supply the missing reach
weights and concrete-combo mapping.

The domain APIs `pe_external_realization_reach_exact` and
`pe_external_realization_reach_weighted_exact` emit exact joint
root-to-decision probabilities for an enumerable `pe_external_game_t` under
its frozen behavioral policy. The game must provide the policy callback;
missing policies are rejected rather than replaced by an implicit uniform
strategy. The first API uses uniform elementary chance outcomes; the second
requires the adapter to supply normalized probabilities for each enumerated
chance outcome at each chance state. Both include every player's action
probabilities, preserve zero-reach decision states, and obey the exact
traversal's node/time budgets. They report each concrete state separately so an
adapter can join it to hand and context identities. Weighted chance applies to
realization reach only; best-response evaluation retains its existing chance
semantics.
It does not load `.pe_sol` or Monker files, infer card identities, or verify a
policy/context hash; those native report weights therefore remain explicitly
unverified until a source adapter binds this traversal to their artifacts.

When a source strategy uses the same information-set keys as the external game,
`pe_external_realization_reach_by_infoset_exact` and its weighted counterpart
sum concrete-history reach for each key and emit one row per information set in
ascending key order. They retain zero-reach keys and validate that each key has
one actor and legal-action count. The caller must provide a nonzero node budget;
rows are emitted only after the full traversal succeeds. This gives native-key
consumers a bounded join input, but it does not remove the need for an adapter
to bind the game, policy, context and source artifact identities.

The current `pe_preflop_allin_game` lane is not an eligible source for that
exact traversal. Its `pe_external_game_t` exposes `sample_chance_child` for
private deals and runouts, but does not expose `chance_outcome_count` plus
`apply_chance` for exhaustive enumeration. The exact traversal therefore
returns its explicit unsupported-chance status for this game. Replacing the
sampler with a uniform outcome count would also be incorrect for weighted
ranges: a sampled deal's proposal/importance weight is not represented by the
unweighted exact traversal's uniform elementary-chance contract. The weighted
exact reach API accepts enumerated outcomes with their normalized chance
probabilities, but this sampler-only lane still cannot use it without an
enumerating adapter. This lane may produce
sampled estimates with their sampling provenance, but must not publish those
as exact realization reach. A future adapter needs to enumerate the declared
range/deck outcomes with their actual probabilities (or a mathematically
equivalent weighted-chance port), bind the frozen average policy loaded from
the source artifact, and preserve the resulting concrete hand and decision
context identities before it can emit verified source reach.

## Consumer capability examples (v1)

The small fixtures in
`tests/fixtures/strategy-analysis-consumer/v1/` pin the distinction between
what a consumer can display and what it can safely score. They are synthetic
contract examples, not solver outputs, convergence evidence, or proof that a
real source artifact has the hashes shown. The first is a concrete four-card
PLO row on a synthetic flop; `0xf0` is disjoint from board mask `0x7`. The
other rows deliberately retain unverified context and unit-weight provenance.

| Fixture | Capability demonstrated | Expected consumer behavior |
| --- | --- | --- |
| `concrete-plo4-frequency-only.jsonl` | Concrete four-card mask, ordered legal actions, no EV vector | Show the action probabilities and exact mask. Do not compute a weighted aggregate from its unit fallback, economic grade, or tree navigation. |
| `abstraction-key-frequency-only.jsonl` | An abstract infoset key is distinct from a concrete mask | Show the supplied action probabilities as an abstract row. Do not present the key as a hand, claim combo coverage, or open a concrete hand replay. |
| `estimated-action-ev.jsonl` | A complete conditional-action EV vector with per-action standard errors | Display values as diagnostic estimates with their units and uncertainty. This fixture has unverified context, reach, and EV-source digest, so it cannot produce an economic grade. |
| `unsupported-mapping.expected.json` | A representative hand is claimed for a many-combo key without a validated lossless map | Refuse row export and return an unsupported reason. The file records an expected refusal; it is not an analysis-row schema. |
| `preflop-action-ev-gate.expected.json` | Current `pe-preflop-action-ev/v1` manifest gate | A game fingerprint can support descriptive display, but `trainer_compatible=false` and `context_identity_complete=false` prohibit economic grading. |

Capability eligibility is intentionally cumulative and evidence-based:

| Capability | Minimum evidence |
| --- | --- |
| Display action probabilities | A valid row with finite normalized probabilities and one unique ordered action descriptor per value. Mapping and reach limitations remain visible. |
| Reach-weighted aggregation | A declared nonnegative weight definition and compatible contexts; label exact versus estimated reach and report covered mass separately. Unit fallback and caller-declared unverified weights are not observed reach. |
| Economic grading | `trainer_compatible=true`, `context_identity_complete=true`, exact ordered legal-action identity, a complete conditional-action EV vector with source digest, units and provenance, and explicit coverage/uncertainty handling. Missing or estimated EVs remain diagnostic unless the scoring contract specifically permits and labels them. |
| Full-tree navigation | A separately verified complete topology with unique node/context/action mappings and supported continuation coverage. A single-context analysis row, even with a concrete mask and exact reach, cannot establish adjacent nodes. |

The fixtures deliberately fail the grading and navigation gates. The current
preflop EV manifest does not satisfy the grading prerequisites; do not infer
eligibility from its game fingerprint or from the presence of EV numbers.
`tests/test_strategy_analysis_examples.py` checks the fixture schemas,
action-order/probability invariants, uncertainty coverage, and the explicit
refusal/gate examples without requiring a solver, GUI, or private artifact.

For live solver queries, `pe_solver_strategy_with_presence` exposes a bounded,
caller-owned presence buffer alongside the existing policy view. A zero flag
means the average-policy storage had no mass for that combo; it is not evidence
about reach or legality. The legacy query keeps its uniform fallback unchanged.
The solution-report CLI does not yet use this live-solver API.

`pe_strategy_analysis_summarize_v1` consumes the validated stream without
retaining individual rows. It reports reach-weighted action probability mass,
per-action EV sums and denominators, and frozen-policy value, best-action
value, and local regret over the same complete-EV rows. Missing EV rows remain
outside the EV denominator and are counted in coverage. These are local,
context-specific summaries, not a whole-game exploitability certificate.

`pe_plo4_strategy_analysis` adapts the bounded PLO4 profile callback to the
consumer-neutral analysis batch contract. It preserves four exact decision
contexts, concrete four-card masks, exact joint reach weights, canonical
check/bet or fold/call descriptors, and optional conditional EVs computed
under the frozen continuation. The caller must provide complete context
identities and provenance hashes; the adapter compares each emitted context
with the declared one and rejects incompatible actors, boards, ordinals,
actions, probabilities, masks, or EV kinds. It does not import a policy from
`.pe_sol` or Monker and does not verify the caller's referenced artifacts.

Hold'em and native/Monker source coverage, PLO5/PLO6 bounded-memory checks,
source-backed verification of context-component hashes, and broader verified
reach/EV adapters remain open acceptance work; #455 must stay open until those
data paths are audited and supported or explicitly documented as unsupported.
The versioned eligibility contract above documents which capabilities each
current data path may use and refuses the others with explicit reasons.

The solver domain exposes `pe_strategy_context_v1_t` for the immutable
identity fields and `pe_strategy_context_v1_compare` for exact, explicitly
mapped, incompatible, and unknown outcomes. Context references must be
SHA-256-shaped; this verifies encoding, not the external artifacts themselves.

## Bounded streaming row contract

`pe_strategy_analysis_source_v1_t` is an additive solver-domain callback
contract for producers that can supply decision rows. `pe_strategy_analysis_stream_v1`
pulls at most 1,024 rows per batch and stops at five million rows. Each source
declares a complete context, a canonical ordered action vocabulary, a concrete
hand-mask or abstraction-key mapping with its provenance hash, and a named
weight definition with a provenance hash. It does not allocate per row.

Rows carry a stable ordinal, a hand or abstraction identity, a nonnegative
reach weight, and probabilities in the declared canonical action order. The
adapter rejects action-count mismatches, non-normalized probability vectors,
duplicate or out-of-order ordinals, invalid concrete masks, negative or
non-finite weights, and malformed provenance references. Zero-reach rows are
preserved and counted separately. `UNIT_FALLBACK_UNVERIFIED` is an explicit
weight kind; it is never described as observed reach.

Conditional action EVs and per-action standard errors are optional on each
row. Their source and uncertainty provenance are declared separately, missing
rows are counted as missing, and raw counterfactual or best-response values
cannot be passed as conditional action EVs. The consumer callback receives a
borrowed batch synchronously and must finish using its arrays before returning.

This contract lets a producer that already has trustworthy rows stream them
through the same validation and coverage accounting. A host-supplied v2 game
manifest can provide concrete identity and exact reach for native `.pe_sol`
rows under the one-mask-per-key rule; those values are not inferred from the
`.pe_sol` bytes. The Monker analysis stream still lacks concrete row identities
and verified denominators. Neither source adapter currently binds conditional
action EV and uncertainty to the analysis context, so those remain unavailable
unless a matching evidence producer supplies them.

Consumers that need a compact report can call
`pe_strategy_analysis_summarize_v1`. It accumulates action probability mass by
reach, conditional EV sums with per-action reach denominators, and local
frozen-policy regret only on rows that contain a complete conditional EV
vector. It retains no per-row storage and carries the stream's coverage
denominators into the result. The summary describes one decision context and
does not certify full-game strategy quality.

## Decision scoring primitive (#456)

`pe_strategy_decision_score_v1` scores a selected legal-action index against
conditional action EVs in one already-validated decision context. Its EV loss
is `best_action_ev - selected_action_ev`; an optional standard-error vector
produces the conservative difference uncertainty
`multiplier * hypot(se(best), se(selected))`. The result classifies the choice
as within a declared tolerance, materially worse, uncertain, or EV unavailable.
It rejects out-of-range action indexes and invalid EV/uncertainty inputs. When
EVs exist but standard errors are omitted, the loss is only a point estimate
and classification remains `UNCERTAIN`; a missing EV vector returns
`EV_UNAVAILABLE`. Action frequency is never used as a proxy for economic loss.

This is a solver-domain primitive only. Callers must first ensure the action
index and EV vector belong to the same legal vocabulary and exact frozen
context. The `.pe_sol` reader and Monker report still do not provide
conditional action EV or its uncertainty. The trainer therefore accepts an
optional, strict evidence sidecar rather than inferring EV from probabilities.

## PLO4 rule-policy certification (#458)

`pe_plo4_cert_strategy_rules_adapter_init_v1` adapts four complete rule results
to the four information sets of the bounded PLO4 turn/river game. Each rule
result must carry its own complete context identity; the adapter rejects
context, actor, board, shared game-provenance, or legal-action mismatches. A
game-specific callback supplies concrete-hand features. The adapter replaces
only strategy lookup, leaving ranges, blockers, the declared one-street action
tree, showdown payoffs, and independent best-response evaluation in the
original PLO4 certifier.

`PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY` uses the source strategy callback
only where no rule resolves a declared hand. `PE_STRATEGY_RULE_FALLBACK_ABSTAIN`
fails the evaluation on any unresolved declared hand; it cannot publish a
certificate for an incomplete policy. The caller evaluates the frozen source
spec and the adapted spec separately with `pe_plo4_cert_evaluate` or streams
the adapted profile with `pe_plo4_cert_evaluate_profile_rows_v1`. Those results
are comparable only when the caller uses the same original game, ranges,
normalization, evaluator settings, and payoff units. The certificate remains
scoped to the declared heads-up one-bet-size turn/river tree; this adapter does
not extend it to preflop, multiway play, rake, or unsupported betting trees.
Source-policy fallback also requires an explicit scratch-memory cap large
enough for two action vectors over the wider declared range; the allocation is
lazy and is skipped when every hand resolves by rule.

Adapters backed by a `pe_external_game_t` can use
`pe_external_evaluate_action_values` to force each legal root action and
sample the continuation under the adapter's behavioral policy. It returns a
per-action mean and standard error, with deterministic independent seeds and
bounded sample/depth limits. The caller must keep the policy callback and its
backing data unchanged for the whole evaluation and bind the result to the
decision context, action vocabulary, policy artifact, utility units, and
evaluator provenance before writing trainer evidence. This API produces
empirical local estimates; it does not certify equilibrium quality or itself
establish the truth of caller-supplied provenance hashes. No current `.pe_sol`
or Monker source adapter yet performs that binding.

`pe-preflop-solve` uses this evaluator in its report. `--ev-samples N` selects
the number of independent continuation samples per legal action (default 8);
the report prints each action's estimate, standard error, and sample count.
Use `--ev-samples 0` to omit the estimates. `--ev-output FILE` writes the
reported rows as JSONL (`pe-preflop-action-ev/v1`), with action probabilities,
conditional EVs, standard errors, sample counts, node/hand/board details and a
summary stating whether the selected report scope was complete. With the
default row cap, that file may cover only a subset; use `--report-rows 0` to
export every solver infoset or `--query-board CARDS` to export the complete
matching-board scope. Rows whose evaluator failed retain explicit unavailable
values.

The manifest names the solved game. `context_identity` carries the same
`game_fingerprint` the JSON report publishes (root posts, dead money/splash,
stacks, blinds, ranges, tree content), and `context_identity_kind` says so. A
consumer can compare it with the report or checkpoint and refuse an export
from another game.

This JSONL is a diagnostic export, not trainer evidence. Lane B does not write
a `.pe_sol`, and its current infoset view does not reconstruct the complete
per-decision context identity or SHA-256-bound frozen-policy artifact required
by the trainer sidecar. The export marks those facts directly
(`context_identity_complete` stays false) and does not invent the missing
hashes. A native `.pe_sol` or Monker source adapter that can bind
conditional EV to those identities remains outstanding.

### Path from `pe-preflop-action-ev/v1` to trainer evidence

The v1 manifest stays diagnostic-only while it reports
`trainer_compatible=false` and `context_identity_complete=false`. The game
fingerprint is not a complete decision identity and is not sufficient to flip
either flag. To become eligible as trainer evidence, a producer must supply and
bind all of the following:

- a complete decision-context identity (`pe-strategy-context/v1`) with actor,
  street/board, ordered public history, seat state, commitments/stacks, rules,
  payoff, rake, antes, legal actions, range provenance and chance provenance,
  plus verified component artifact hashes when claimed;
- ordered canonical legal action descriptors and an explicit mapping from the
  source action indexes;
- SHA-256-bound source and frozen-policy artifacts and EV provenance bound to
  the same context, action vocabulary and units;
- explicit EV units and definition, sample counts and standard errors for
  estimated action values;
- explicit missingness and fallback semantics: absent EV or strategy rows stay
  unavailable, never zero or a uniform substitute.

Until every item is present and validated, consumers must keep using this
export descriptively. Test `check_pe_preflop_ev_export.cmake` pins both flags
to false even though `context_identity` carries a game fingerprint. The native
strict sidecar (`pe-trainer-ev-evidence/v1` or typed
`pe-strategy-ev-evidence/v2`) remains the supported trainer-evidence path.

For native `.pe_sol` files, `pe-solution-report --trainer-labels FILE` exports
the indexed action map needed by the trainer. It requires `--metadata`,
`--contexts`, and `--context-artifacts`; all 13 artifact roles are verified
before it writes one row per legal action in the original solution action
order. Each row carries the context hash. The `next_key` value is `-` because
the export does not assert a state transition. This supplies action semantics
and context mapping only; it does not supply reaches or conditional EVs.

## Trainer EV evidence sidecar (#456)

Pass the sidecar only in economic mode:

```sh
poker-eval-trainer --solution frozen.pe_sol --scoring-mode economic \
  --labels frozen-action-labels.csv \
  --ev-evidence frozen-ev.tsv --ev-source frozen-evaluator-output.json \
  --session-json session.json
```

The UTF-8 TSV is versioned and has a fixed header followed by one row per
infoset. Every row contains the infoset key, a complete decision-context
identity, the frozen-policy hash, the legal-action-vocabulary hash, the
ordered action descriptors, conditional action EVs, and either a complete
standard-error vector or `-` when uncertainty is unavailable. Vectors use
`|` as their separator and preserve `.pe_sol` action order. The metadata keys
are `solution_sha256`, `units` (`bb`, `chips`, or `percent_pot`),
`ev_provenance_sha256`, `ev_tolerance`, and `uncertainty_multiplier`.
`conditional_action_ev` must not contain raw counterfactual or best-response
values. SHA references use `sha256:` followed by 64 hexadecimal digits.

The trainer computes the solution artifact SHA-256 itself. With `--ev-source`,
it also computes the explicitly selected EV source artifact SHA-256 and
rejects a sidecar bound to different bytes. The EV source path is supplied by
the caller so the sidecar cannot choose which file is treated as provenance.
This verifies artifact identity; it does not certify the producer or
evaluator. For compatibility, omitting `--ev-source` still loads v1 evidence,
but the trainer and session JSON mark its source digest as not independently
checked. The trainer also rejects duplicate infoset keys,
incomplete/malformed hashes, unsupported action descriptors, non-finite EVs,
negative standard errors, mismatched action-vector lengths, and an action
count that differs from the selected `.pe_sol` row. When evidence is present,
the trainer displays its action descriptors in their indexed order and stores
the context and legal-action hashes in each session event. Missing evidence
continues to produce `EV_UNAVAILABLE`; a row with point estimates but no
standard errors is explicitly `UNCERTAIN`.

`--labels` is required whenever `--ev-evidence` is supplied. Include a
`decision_context_hash` column after `next_key` in the labels CSV. For each
scored infoset, the trainer checks that every evidence descriptor maps to the
same action index and that the context hash matches before it presents the
decision or scores an answer. A reordered action vocabulary or a sidecar from
a different context is rejected even when its action count matches. The
compact `.pe_sol` format does not contain action labels or context metadata,
so accepting an EV vector without these independent mappings could assign an
EV to the wrong legal action or decision. Labels remain optional for
frequency-only and mix-practice sessions that do not load EV evidence.

The sidecar is a provenance-bearing adapter input, not a way to reconstruct
context or EV from a bare `.pe_sol`. Its producer is responsible for deriving
the context identity from the complete game/tree/history/seat/rules/payoff/
range/chance context and for ensuring the action and EV vectors came from that
same frozen continuation. The trainer verifies the artifact binding and
cross-field shape; the opaque context/provenance hashes are not signatures and
do not independently prove their producer's claims. Session schema v3 records
the source hash, evidence provenance and whether its digest was independently
checked, units, tolerance, coverage, unknown rows,
per-decision classifications and local EV loss. It makes no global
equilibrium or exploitability claim. Legacy session summaries remain readable.

## Scoring a mixed policy economically

Library consumers that score a policy distribution rather than one sampled
answer can use `pe_strategy_mixed_decision_score_v1`. Given legal action
probabilities `p[a]` and conditional action EVs `Q[a]` from the same frozen
context, it computes the policy's expected value and local regret:

```text
V(policy) = sum_a p[a] * Q[a]
regret    = max_a Q[a] - V(policy)
```

Thus a 70/30 mix between equal-EV actions has zero point-estimate regret; its
frequency split is handled separately by
`pe_strategy_frequency_fidelity_v1`. If action standard errors are supplied,
the scorer uses conservative per-action intervals and the weighted policy
interval to classify the regret as within tolerance, materially worse, or
uncertain. Without standard errors it reports the point estimate but leaves
the classification uncertain. Missing EVs produce `EV_UNAVAILABLE`; action
frequency never substitutes for economic evidence. The score is local to one
decision and makes no equilibrium or global exploitability claim.

In `mix-practice`, `--ev-evidence` optionally enables an additional
`observed_mix_economics` session summary. The trainer scores the learner's
empirical action distribution only for contexts encountered at least twice,
and only after the sidecar's context and action labels match. Its EV loss is
reported separately from sampled-action matches and target-frequency fidelity.
Single-observation contexts are omitted; missing EV rows are counted as
unavailable, never as zero. This is descriptive for the current invocation,
not an estimate of population behavior or a strategy certificate. Session
schema v3 writes `null` for the mean when no repeated context has usable EV.

## Conditional action masses and blocker ablation (#455)

`pe_strategy_conditional_mass_evaluate_v1()` is the bounded solver-domain
contract for one frozen heads-up river context. It takes a complete
`pe-strategy-context/v1`, one concrete hero combo, a declared opponent range
with pre-conditioning reach weights, the frozen opponent response policy, and
caller-supplied conditional continuation EVs. It does not parse ranges,
evaluate poker hands, solve a game, or guess missing values. Supported hands
have 2 to 6 cards, the board has exactly 5 cards, the context is heads-up on
the river, and the query is bounded to 4,096 opponent combos and 8 offered
actions. No per-combo allocation is performed.

Inputs preserve the pre-conditioning range/policy identity, `dead` cards,
canonical action descriptors and their source order. Response and continuation
actions use the #455 canonical vocabulary; output arrays are aligned to the
canonical order. Policy rows are normalized within 1e-6 after checking that
every present row is finite, nonnegative and sums to one. `payoff_provenance_hash`
is a caller-supplied SHA-256 reference; `ev_units` and `weight_measure` label
the units and reach convention. The domain preserves these claims but does not
verify the underlying artifact bytes.

The result separates three things that must not be conflated:

- **Structural blockers** are card-removal facts independent of policy or
  payoff: reference and compatible combo counts, the pre-conditioning mass
  removed by the hero combo, and per-hero-card blocked-combo counts. The
  structural flags only say that the hero combo intersects the declared range
  and/or removes all positive-weight combos.
- **Conditional response masses** are weighted fold/check/call/raise masses
  per offered action and per sizing, normalized by the legal compatible
  opponent reach denominator. The pre-conditioning reference masses and their
  differences (`blocker_removed_*`) are reported separately, so a blocker
  ablation never changes the structural flags and never treats a negative
  probability delta as impossible.
- **Conditional action EVs** are normalized by the same compatible denominator.
  `unnormalized_counterfactual_value` is the raw weighted sum and is never
  substituted for conditional EV. Local regret compares the supplied frozen
  hero policy value with the best conditional action EV at this context only;
  it is not a global best response, NashConv or exploitability claim.

The result classifies the query as `ok`, `zero_compatible_mass` or `unknown`.
Zero compatible mass keeps the structural facts and pre-conditioning reference
visible but leaves conditional probabilities and EVs unavailable. A missing
policy or continuation-EV row for a positive-weight combo sets an explicit
unknown reason and availability flag instead of using zero or a uniform
fallback. Estimated continuation EVs require explicit per-combo standard
errors; the reported SE is `sqrt(sum(w_i * se_i)^2) / compatible_mass`, and
missing uncertainty rows are marked unknown while complete point estimates
stay visible. Exact values remain available where only another action lacks
rows. Invalid descriptors, weights, cards, contexts or budget overruns fail
closed with a named status.

`tests/test_pe_strategy_conditional_mass.c` exercises PLO4, Hold'em, PLO6,
permuted source actions, mixed responses, zero mass, missing policy/EV/SE
rows, estimated values, local regret and invalid inputs. The versioned fixture
`tests/fixtures/strategy_conditional_mass_v1.json` has nine examples
(`pe-strategy-conditional-mass-examples/v1`), including an exact small PLO4
river showdown where continuation EVs are recomputed by independent standard
library enumeration in `tests/test_strategy_conditional_mass.py`. The fixture
names `pe-strategy-analysis-row/v1` and `pe-strategy-retained-value/v1` as its
consumer schema and metric contract; no second solver or external consumer is
required. CTest registers `test_pe_strategy_conditional_mass` and
`pe_strategy_conditional_mass_examples`.
