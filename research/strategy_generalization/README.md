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

The separate C fixture
`test_pe_strategy_scorecard:check_scorecard_profile_uses_independent_plo4_br`
evaluates a complete bounded PLO4 scorecard profile with the exact same-game
best-response certifier. CTest runs the C fixture with a report destination,
then passes that validated report to `run_bounded_study.py` for combination
with the matched held-out comparison:

```sh
PE_STRATEGY_GENERALIZATION_BR_REPORT=/tmp/plo4-br.json \
  build/macos/tests/test_pe_strategy_scorecard
python research/strategy_generalization/run_bounded_study.py \
  --tool build/macos/tools/pe-strategy-rules \
  --br-report /tmp/plo4-br.json \
  --output research/strategy_generalization/results/bounded-study-synthetic-v1.json
```

The published report records the source constant policy at NashConv 5 chips
(exploitability 2.5) and the learned constant-action scorecard at NashConv 10
(exploitability 5) in the same declared PLO4 river tree. This is a bounded
synthetic comparison, separate from the four-row flop held-out fixture; it is
not a global exploitability result for that CLI comparison. The scorecard
ties the lower-complexity training-selected constant baseline on held-out
local EV loss. The report therefore records NO-GO for production use of
LLM-proposed rules: there is no real-model result, and this fixture provides
no evidence that the extra rule complexity improves on the simpler baseline.
This is not a conclusion that LLM candidates cannot help on other data.

## Scope and trust boundary

These research tools provide provenance, leakage controls, typed mock
candidate replay, and finite-fixture local metrics. They do not claim
out-of-domain poker performance or certify a complete strategy. Production
results must be recomputed by the deterministic solver evaluator for the exact
game and action mapping. Incompatible contexts remain unsupported. Reports
must not treat candidate-supplied certificates or numerical claims as evidence.

This bounded study reports in-domain synthetic results, a same-game BR pair,
explicitly unsupported OOD transfer, uncertainty limits, and an LLM GO/NO-GO.
It does not complete issue #555: diverse resolved PLO profiles, independent
board/tree families, a real-model experiment when one is available, and
cross-context uncertainty remain outstanding. Run
`ctest -R pe_strategy_generalization_bounded_study` to reproduce the C fixture
and composite report in the build tree.
