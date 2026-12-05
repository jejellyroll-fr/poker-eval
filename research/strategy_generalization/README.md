# Strategy generalization research protocol

This package starts the reproducible split-manifest layer for issue #555. It
is an offline research adapter and does not add a solver dependency or change
runtime behavior.

## Grouped split manifest

`splits.py` reads `pe-strategy-generalization-campaign/v1` JSON. Every case
records hashes for its exact game context and exported rows, plus stable IDs
for its solver tree family, board/suit-isomorphism class, range family, and
trajectory. Cases sharing any one of these protected identifiers are joined
into one connected group. This prevents duplicate row exports or contexts,
suit-isomorphic boards, sibling trees/ranges, or checkpoints from the same
trajectory crossing a split. An exact context hash cannot be assigned to two
different board isomorphism classes.

The campaign seed deterministically assigns whole groups to training,
validation, and a final test partition. The report includes all source hashes,
group IDs, split membership, and explicit false claims for any strategy
evaluation or model-supplied numerical result. The script does not read or
modify source exports.

```sh
python research/strategy_generalization/splits.py \
  campaign.json --output split-report.json
```

Each case has this shape:

```json
{
  "case_id": "plo4-river-board-family-01",
  "game_context_sha256": "<64 lowercase hex characters>",
  "rows_sha256": "<64 lowercase hex characters>",
  "tree_family": "river-tree-v1",
  "board_isomorphism_class": "board-class-01",
  "range_family": "weighted-range-01",
  "trajectory_id": "solver-seed-01"
}
```

The campaign requires at least three independent connected groups. This
minimum ensures train, validation, and test are each non-empty. A shared
identifier joins cases transitively, so a group that becomes too large fails
instead of silently leaking across partitions.

## Typed replay candidates

`candidate_replay.py` accepts only bounded integer score rules over a caller
provided feature allowlist. It rejects fabricated features, illegal actions,
duplicate predicates, contradictory overlapping rules, malformed claims, and
context transfers without an exact SHA-256 match. There is no model client;
the same interface can replay a checked-in/mock proposal in CI.

For supported fixture rows, the verifier selects actions and recomputes
coverage, local regret, EV delta versus the source, and total variation from
reach weights, action EVs, and source probabilities. It hashes candidate
claims for audit, flags false and unsupported claims, and never consumes their
values as evidence. Its report states that it contains no certificate and
that independent best response is unsupported.
These finite-fixture metrics do not substitute for the bounded PLO4 profile
certifier.

`evaluate_deterministic_baselines` measures uniform legal action and
lowest-action-ID policies on the same held-out rows. A validated integer
scorecard proposal can be passed through `evaluate_candidate`, which recomputes
the same metrics over its covered rows. The caller must pass rows from the
final held-out partition; this module does not promote training or validation
rows into test evidence.

## Issue #554 comparison fixture

`compare_scorecard_fixture.py` runs the existing C `pe-strategy-rules` CLI
twice on the versioned four-row PLO4 flop fixture: once for the integer
scorecard and once for the dominance-rule sweep. It also selects a constant
action using training EV only and evaluates it on the identical held-out rows.
It rejects the comparison unless scorecard and dominance rule share the same
context, held-out rows, coverage, and declared complexity units. Both are
evaluated with a maximum complexity budget of two units. The constant-action
baseline is evaluated under that same budget; its realized complexity is zero,
so it is reported as a cheaper point rather than mislabeled as an equal-size
model.

The recorded result is in
[`results/scorecard-comparison-synthetic-v1.json`](results/scorecard-comparison-synthetic-v1.json).
On this tiny synthetic fixture, the scorecard and dominance rule each have
complexity 2 and 100% coverage; held-out mean local EV loss is 2.5 for the
scorecard and 7.5 for the rule. The scorecard therefore improves by 5 EV units
per reach over the matched rule. It ties the training-selected constant action
baseline at 2.5, so it shows no gain over that simpler policy. The training
source favors action 0 by frequency (3:1), while conditional EV favors action
1 (7.5 versus 2.5). No variance estimate is justified by four rows.

## Bounded exact PLO4 profile matrix

CTest runs the scorecard fixture three times with deterministic profile IDs.
The profiles vary rank-pattern board, disjoint two-combo ranges and weights,
pot, stacks, and bet size; each has fresh decision-context hashes. Each source
and simplified policy is evaluated by the exact same-game PLO4 river
best-response certifier. The study adapter rejects duplicate profile, board,
range, or context identities and publishes per-profile NashConv plus
descriptive min/max/mean deltas:

```sh
for profile in 0 1 2; do
  PE_STRATEGY_GENERALIZATION_PROFILE="$profile" \
  PE_STRATEGY_GENERALIZATION_BR_REPORT="/tmp/plo4-br-$profile.json" \
    build/macos/tests/test_pe_strategy_scorecard
done
python research/strategy_generalization/run_bounded_study.py \
  --tool build/macos/tools/pe-strategy-rules \
  --br-report /tmp/plo4-br-0.json /tmp/plo4-br-1.json /tmp/plo4-br-2.json \
  --output research/strategy_generalization/results/bounded-study-synthetic-v2.json
```

In this fixed synthetic matrix, the simplified policy has a larger NashConv
than its source in all three profiles: the paired increase ranges from 7.5 to
18.25 chips (mean 13.25). This is an exact result for these declared fixtures,
not a confidence interval, population estimate, or proof about other PLO
games. The matrix shares one fold/call tree family; it does not establish
cross-context transfer. The separate four-row flop comparison still ties the
lower-complexity training-selected constant baseline. The report retains
NO-GO for production use of LLM-proposed rules because no real-model result is
available and the current fixtures provide no benefit over the simpler
baseline.

## Scope and trust boundary

These research tools provide provenance, leakage controls, typed mock
candidate replay, and finite-fixture local metrics. They do not claim
out-of-domain poker performance or certify a complete strategy. Production
results must be recomputed by the deterministic solver evaluator for the exact
game and action mapping. Incompatible contexts remain unsupported. Reports
must not treat candidate-supplied certificates or numerical claims as evidence.

This study reports synthetic in-domain rows, three exact PLO4 BR fixtures,
explicitly unsupported OOD transfer, uncertainty limits, and an LLM GO/NO-GO.
It does not complete issue #555: the strategy rows are not yet produced from
diverse solver-resolved profiles, the river matrix shares one tree family, and
cross-context held-out transfer is not measured. Run
`ctest -R pe_strategy_generalization_bounded_study` to reproduce the C fixture
and composite report in the build tree.
