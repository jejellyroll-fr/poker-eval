# Original-game quality under a fixed time budget

The campaign compares identity, card, action and combined abstractions on
the same bounded PLO4/5/6 turn/river games. It uses three isolated process
repetitions per mode and nine checkpoints through 500 iterations. The budget
includes cold preprocessing, solve and cumulative checkpoint verification.
It excludes process startup and report serialization.

For each budget, the report selects the latest checkpoint whose measured
phase time fits. A budget without a completed checkpoint has no quality
estimate. A run that reaches the final checkpoint is marked as horizon
exhausted. The comparison never interpolates between checkpoints. Positive
candidate-minus-identity NashConv means worse original-game quality.
Timing differences can change the selected checkpoint across repetitions.

The [source report](fixed_budget_turn_source_v1.json.gz) contains all timed
measurements. The [frozen policies](fixed_budget_turn_frozen_v1.json.gz)
were checked by the independent evaluator. All 324 timed checkpoints match
the corresponding frozen policy hashes and measurements. The
[summary](fixed_budget_turn_results_v1.json) records the source identities,
per-budget observations and paired differences.

```sh
OPENBLAS_NUM_THREADS=1 python3 -m research.abstraction_eval.fixed_budget_quality \
  --capture /tmp/new-turn-source.json.gz --output /tmp/new-budget-summary.json
OPENBLAS_NUM_THREADS=1 python3 -m research.abstraction_eval.fixed_budget_quality \
  --source research/abstraction_eval/fixed_budget_turn_source_v1.json.gz \
  --frozen research/abstraction_eval/fixed_budget_turn_frozen_v1.json.gz \
  --output /tmp/audited-budget-summary.json
OPENBLAS_NUM_THREADS=1 python3 -m unittest research.abstraction_eval.test_fixed_budget_quality
```

The finite games use a single pot-sized bet and no raises or rake. These
measurements do not establish full-deck or preflop quality. The frozen audit
checks policy identity and independent values, not the authenticity of host
timings. The new capture command alone does not create a frozen archive.
