# CARS learned decisions — pilot and audit

Issue #415. This is the M0/M1 research pilot. It makes no claim of a trained
LightGBM or RLCD policy and does not change the C solver or its defaults.

## Interface audit

- `pe_plan_resolve` in `pe_solver_plan.h` resolves immutable configurations
  against provided capabilities. `pe_plan_estimate` checks a declared problem
  size against a host budget. Registry acceptance alone does not establish
  runtime correctness or a target certificate.
- The solver exposes pause, resume, stop and progress in `pe_solver.h`.
  These hooks do not establish that regret state can be transferred between
  algorithms. The pilot always starts a fresh solve.
- `pe_cd_cfr_schedule` and the snapshot checks in
  `pe_cd_cfr_scheduler.h` provide the existing #356 certificate-aware
  allocation contract. `pe_work_priority.h` supplies deterministic ordering
  from uncertainty, coverage and age. Neither is replaced here.
- The benchmark runner in `benchmarks/protocol/v1` binds a game manifest,
  strategy, independent verification, conditions and resource measurements.
  The pilot uses its command interface and retains raw run directories.
- `guard.py` is a research contract for an initial decision. A caller supplies
  a resolver and estimated costs. The guard checks snapshot identity, feature
  schema, prediction identity, eligibility and declared budget, then logs its
  reason. Explicit requests fail closed if ineligible. A missing model,
  out-of-distribution input or low confidence may select the eligible fixed
  fallback. The pilot tests the guard with a stub resolver. Native resolver
  binding, model artifact verification, actual resource enforcement and
  execution are still required for deployment.

LightGBM is a candidate for structured features. Its [license](https://github.com/lightgbm-org/LightGBM/blob/main/LICENSE)
is MIT and its [C API](https://lightgbm.readthedocs.io/en/stable/C-API.html)
documents model loading and prediction. A release must pin and review the
actual dependency and its transitive licenses. No ML dependency is linked
into the normal C build. RLCD objective experiments remain separate from
supervised LightGBM training.

## Paired pilot

Run from the repository root with Python 3 and Git. Choose a new output
directory for each collection.

```sh
python3 -m unittest research.rlcd.test_pilot -v
python3 -m research.rlcd.collect --output /tmp/cars-kuhn-pilot \
  --seconds 0.5 --repeats 3 --seed 20261130 --cpu-model "YOUR CPU MODEL"
```

The two actions are fresh tabular Kuhn solves. The `cfr` action uses regret
matching with uniform averaging. The `cfr_plus` pilot uses simultaneous
regret matching with nonnegative clipping and linear averaging. It is a
bounded reference variant, with no assertion of parity with the native
CFR+ implementation. Traversal uses the existing CD-CFR Kuhn reference.
A separate normal-form evaluator checks the serialized frozen policy by
enumerating pure responses. Unit tests also compare that evaluator with
the existing exhaustive reference.

The adapter and verifier require the pinned Kuhn manifest identity. Each run
starts a fresh process with a warm filesystem cache designation. The time
horizon covers traversal only. The runner records full process and
verification wall time and solver peak RSS separately. A run that exceeds the
declared RSS budget is ineligible for a success label. This is a post-run
measurement and does not enforce an OS memory limit. The collector randomizes
action order per repeat, replays the exact iteration count outside the
measurement, and checks the strategy hash. It records source file hashes,
revision, cleanliness, environment and decision-time features. Reports,
verification, logs, strategies and replay artifacts remain in the output
directory. Failed verification or replay produces an unknown label.

The pilot label is at least 10% lower verified exploitability for the
candidate than CFR at the same traversal horizon. Target attainment at 0.05
is recorded separately. This label does not measure time-to-target or
end-to-end improvement. An unavailable verifier is unknown quality. The
decision records include a schema version. The guard checks the resolved plan
snapshot and abstains when calibration evidence is missing. The features are
limited to player count, information-set count, time horizon and
memory budget. Hashes and future outcomes never enter the feature vector.

## Measured pilot

The checked-in `results/kuhn-pilot-v1` contains three paired runs on Apple M5
with a 0.5-second traversal horizon. All six policies passed independent
verification and iteration replay. Median exploitability was 0.00475 for CFR
and 0.00217 for the clipped variant. Median process-plus-verification time
was 0.572 and 0.573 seconds respectively. The corpus identifies the source
revision and hashes. The retained files include the reports, frozen policies,
verifier output and solver output. The collector can regenerate full run
directories with commands, logs and replay artifacts.

These six runs cover one game and one horizon. They cannot establish
generalization, calibration or a benefit from a learned policy.

## Research plan

The first pilot has a single game and no meaningful held-out diversity.
Collect bounded Leduc, weighted river and representative PLO4 cases only
after their adapters and independent verifiers are available. Group splits by
game and related fixture family before training. Keep calibration and final
test groups disjoint. Use matched seeds, repeated runs and recorded hardware.
Retain timeouts, failures, censored targets and unknown verification separately.

For M2, compare logistic regression, LightGBM and a compact MLP on the same
split. Fit calibration on the calibration split and report Brier score,
log loss, reliability with counts, risk versus coverage, and subgroup
results. For M3, compare a proper-score supervised MLP with a documented
RLCD-inspired objective using matched architecture and compute. Record
exploration and training cost. No claim of RLCD benefit follows from
calibration alone.

Before M4, preregister the strongest fixed and deterministic scheduler
baselines, quality target, hard budgets and paired grouped uncertainty
estimates. Measure feature extraction, loading, inference, transition and
verification in end-to-end wall time. The provisional gate is 20% lower
median time-to-target or 25% lower peak memory at matched independently
verified quality, without reduced attainment or budget breaches. Model
overhead must be at most 5% of wall time. An insufficient sample is
inconclusive. No production integration is authorized by this pilot.

## Offline grouped calibration

The additional Leduc and weighted PLO4 river adapters use the same benchmark
protocol. Leduc uses OpenSpiel CFR/CFR+ and a separate OpenSpiel best-response
evaluation of the serialized policy. The PLO4 fixture uses four hands per
seat, weighted compatible deals and the existing rational river BR oracle.
Both use fresh solves and a fixed traversal-time horizon. The PLO4 CFR+ variant
uses simultaneous updates with clipping and linear averaging. It is not a
claim of parity with the native solver.

The PLO4 registry includes the certified K9 river and four additional boards
from the time-to-target spot list. Each fixture pins its generated weighted
private ranges and protocol manifest by SHA-256. These five bounded games
provide distinct board groups for splitting, with suit-isomorphic boards kept
together. They do not establish coverage of full PLO4. Available names are
`plo4`, `plo4_a7_dry`, `plo4_qj_wet`, `plo4_77_paired` and
`plo4_t9_coordinated`. Assign entire board groups to splits before collection.
If training or calibration lacks either outcome, the trainer refuses to fit.

The retained `results/plo4-board-groups-v1` collection contains four new
boards, two paired repeats each, at a 0.5-second traversal horizon on Apple M5.
All 16 policies passed the independent verifier and iteration replay. All
eight pairs met the exploratory improvement label. The split in
`sources.json` is illustrative and was assigned after collection. It cannot
support training or calibration because the negative class is absent.
The source revision and environment are recorded in each corpus. The archived
command manifests use paths relative to their current locations.

Use Python 3.11 and the optional pinned dependencies in
`research/rlcd/requirements-calibration.txt`. LightGBM may also require the
platform OpenMP runtime. Collect into new directories outside the checkout
from a clean commit, for example

```sh
python3 -m research.rlcd.collect_fixtures --fixture leduc --output /tmp/cars-leduc \
  --seconds 1 --repeats 3 --cpu-model "YOUR CPU MODEL"
python3 -m research.rlcd.collect_fixtures --fixture plo4 --output /tmp/cars-plo4 \
  --seconds 1 --repeats 3 --cpu-model "YOUR CPU MODEL"
python3 -m research.rlcd.collect_fixtures --fixture plo4_a7_dry --output /tmp/cars-a7 \
  --seconds 1 --repeats 3 --cpu-model "YOUR CPU MODEL"
python3 -m unittest research.rlcd.test_calibration -v
```

A corpus list has schema `pe-cars-corpus-list/v1` and a `sources` array.
Each entry supplies a corpus path relative to the list, its SHA-256, a
family identifier and a split of `train`, `calibration` or `test`.
Assign all related fixtures and repeats to the same split. The loader also
rejects the same game digest appearing in multiple splits, unverified
evidence, missing replay matches and over-budget runs. The original Kuhn
pilot corpus is accepted as well.

For PLO4, the loader additionally groups boards under all global suit
permutations. Boards with the same ranks and suit pattern cannot cross splits,
even when range weights or manifest identifiers differ. Board order is ignored
for this fixed-river guard. Group related boards and trajectories explicitly
by family as well. This check does not establish independence of other families.

```sh
python3 -m research.rlcd.calibration --manifest corpus-list.json --output /tmp/cars-model
```

Training compares logistic regression, a two-layer supervised MLP and
LightGBM using fixed hyperparameters. Sigmoid calibration is fitted only on
the calibration split. The report includes raw and calibrated Brier score,
log loss, ten equal-width reliability bins, ECE, risk versus coverage,
and test-family results. The LightGBM text model and metadata include
feature ordering, calibration coefficients, training bounds and hashes.
`calibration.predict` refuses inputs outside the training bounds. These
bounds are a basic applicability check and carry no statistical guarantee.

The small fixtures and repeated runs do not establish independent
generalization. Training requires both outcomes in the training and
calibration splits and distinct game digests across splits. Collect more
independent families if these conditions are unmet. The test suite uses
synthetic labels to check training mechanics. No trained model is shipped
or connected to the native solver. RLCD objective experiments, broader
weighted fixtures and end-to-end comparisons remain open.

The checked-in [pilot corpus list](results/pilot-corpus-list.json) binds
three paired runs per fixture to their benchmark, policy, verification and
replay artifacts. On Apple M5 at a one-second traversal horizon, the
candidate met the 10% improvement label in three of three PLO4 pairs and
two of three Leduc pairs. The Kuhn pilot used a different horizon.
The example split is refused because the historical Kuhn corpus lacks
retained replay strategies. Even with those restored, its training labels
contain only one class. These measurements do not support a calibrated policy.
## Research decision

No production integration is authorized. The pilot has insufficient game diversity
to establish calibration or a learned-policy advantage. Continue only with
independently verified grouped data and the preregistered M4 gates above.

The 10% exploitability reduction is an exploratory fixed-horizon label
predeclared in the pilot, separate from the 20% time-to-target or 25% memory
M4 gate. Pairs with solve times outside 5% of the horizon or differing by
more than 5% of the horizon are recorded as unknown. The loader retains
unknown reasons and rejects mismatched evidence. Historical reports remain
unchanged. Regenerate command specs to use the portable runner placeholders
{python}, {repo_root} and {game_manifest}.

## Proper-score objective ablation

`objective_ablation` compares a supervised Brier-loss MLP with two estimators
of a Gaussian-logit exploration objective. All use the same 64-by-64 tanh
network, initialization, minibatch order, Adam budget and grouped splits.
The pathwise estimator differentiates the squared error of the sampled
probability. The policy-gradient estimator multiplies that same loss by the
Gaussian log-density derivative, subtracting a sample-independent baseline.
Both estimate the gradient of the expected sampled Brier loss. The deployed
probability for evaluation is the sigmoid of the mean logit. Exploration
can therefore change calibration. This is an RLCD-inspired contextual
experiment and does not implement a sequential solver policy.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -m \
  research.rlcd.objective_ablation --synthetic --output /tmp/ablation.json
python3 -m unittest research.rlcd.test_objective_ablation -v
```

Use `--manifest corpus-list.json` to evaluate verified solver observations.
The existing grouped split and class-diversity checks apply. The report
contains raw and separately sigmoid-calibrated test metrics, per-family
results and timings for three seeds. The checked-in synthetic report only
demonstrates the mechanics. The test compares the expected policy gradient
with the pathwise gradient and a finite difference by Gaussian quadrature.
The current verified pilot lacks sufficient independent groups for a real
ablation. No decision utility, speedup or production benefit is established.

