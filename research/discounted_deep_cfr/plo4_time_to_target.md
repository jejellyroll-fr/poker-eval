# Neural PLO4 time to target

This pilot measures frozen Deep DCFR+ and Deep PDCFR+ policies on the synthetic
[weighted PLO4 river fixture](../sequence_form/fixtures/weighted_plo4_showdown_v1.json).
It covers the finite one-street, two-player zero-sum tree in that fixture.
It does not establish equivalence to the native PLO4 benchmark corpus or
certify a full-game poker strategy. The native cross-solver comparison in #284
remains open.

## Method

Each checkpoint trains an average-policy copy on the available strategy
reservoir using a separate random stream. The training trajectory continues
unchanged. The exported policy is evaluated by the independent sequence-form
linear program and OpenSpiel best response, with agreement required to 1e-6.
Exploitability is the mean unilateral improvement. Divide by the initial pot
of 2 utility units to obtain the reported pot fraction. One bet is 1 unit.
The targets 0.001, 0.0005 and 0.0001 are 0.1%, 0.05% and 0.01% of the pot.
The 15% and 10% targets are exploratory diagnostics.

The campaign uses seeds 1–3, 20 iterations, 40 trajectories per player per
iteration, checkpoints 1/5/10/20, CPU float32 networks and one Torch thread.
Both variants use alpha 2 and gamma 2, with learned and zero baselines.
Each run is a fresh process. The saved report records software versions and
platform information. Results depend on the machine and current load.

The first observed checkpoint at or below a target defines the hit. No
interpolation is applied. Unreached targets are right-censored at the final
checkpoint. The reported elapsed time includes earlier checkpoint evaluations.
Solve time includes fixture and game setup, training and the current
average-policy fit. It excludes certification, export, previous checkpoint
fits and process startup. Process wall time includes startup and all checks.
Sampling time includes replay writes. Replay-write time is a subset of
sampling time. Model bytes count parameter tensors and exclude optimizer
state. Replay bytes are Python object-size estimates, with shared objects
counted once per buffer. Peak RSS is the process high-water mark.

## Recorded pilot

The [v1 campaign](results/plo4-time-to-target-v1/summary.json) ran on
macOS arm64 with Python 3.11.15 and Torch 2.7.1. All 48 checkpoint policies
passed both evaluators. The final normalized exploitability ranged from
9.05% to 14.13% of the pot.

| Variant | Baseline | 15% hits | Median elapsed at 15%, seconds (range) | 10% hits |
| --- | --- | --- | --- | --- |
| Deep DCFR+ | learned | 3/3 | 0.403 (0.395–0.533) | 1/3 |
| Deep DCFR+ | zero | 3/3 | 0.425 (0.396–0.501) | 1/3 |
| Deep PDCFR+ | learned | 3/3 | 0.444 (0.410–0.605) | 1/3 |
| Deep PDCFR+ | zero | 3/3 | 0.407 (0.405–0.524) | 1/3 |

No run reached 5% or any of the three tighter targets. These timings are
exploratory and do not establish a speed advantage at the benchmark targets.
The median final training time across runs was 0.615 seconds. Peak process
RSS ranged from 390,725,632 to 396,427,264 bytes. The report retains individual
seed results, sampling and replay costs, inference, certification and memory.

## Reproduce and audit

From the repository root, with the research Python dependencies installed

```bash
python research/discounted_deep_cfr/time_to_target_plo4.py \
  --fixture research/sequence_form/fixtures/weighted_plo4_showdown_v1.json \
  --output /tmp/plo4-time-to-target --iterations 20 --traversals 40 \
  --checkpoints 1 5 10 20 --targets 0.15 0.10 0.05 0.001 0.0005 0.0001 \
  --seeds 1 2 3

python research/discounted_deep_cfr/audit_plo4_time_to_target.py \
  /tmp/plo4-time-to-target-archive --archive-from /tmp/plo4-time-to-target

python research/discounted_deep_cfr/audit_plo4_time_to_target.py \
  research/discounted_deep_cfr/results/plo4-time-to-target-v1 \
  --certify-fixture research/sequence_form/fixtures/weighted_plo4_showdown_v1.json
```

The campaign output contains a summary and per-run policies. The archived
[summary and policies](results/plo4-time-to-target-v1/) retain the exact
policies used for certification. The audit checks their hashes and can
recompute both best-response evaluations.
