# PLO4 transfer time to target

The original v1 archive below excludes the source-policy export from solve
time. Its archived timings cannot be corrected retrospectively. The v2
campaign includes that export, records parameter counts and replay occupancy
at each checkpoint, and reports per-seed resources and timing spreads.
The audit checks timing sums and the requested workload and targets.

This experiment trains on the source river game and evaluates the frozen
average networks on the seven games in the transfer fixture. It records
independent sequence-form LP and OpenSpiel certificates at iterations 1, 5,
10 and 20. Both discounted and predictive variants use learned and zero
baselines, with seeds 1, 2 and 3. The [archive](results/plo4-transfer-time-target-v1/)
contains every policy, certificate, timing, configuration and the summary.

The [v2 archive](results/plo4-transfer-time-target-v2/) includes the source
export in solve time. The table shows medians and ranges over three seeds.
Peak RSS includes imports and all split evaluations. Target times and
per-seed model and replay measurements are in the summary.

| Variant | Baseline | Solve seconds, median [min, max] | Peak RSS MiB, median [min, max] | Source hits at 0.1 |
| --- | --- | --- | --- | ---: |
| Discounted | Learned | 1.445 [1.439, 1.640] | 419.859 [419.484, 420.031] | 1/3 |
| Discounted | Zero | 0.793 [0.778, 1.015] | 417.875 [417.469, 423.953] | 1/3 |
| Predictive | Learned | 2.155 [1.963, 2.626] | 419.891 [419.531, 420.219] | 1/3 |
| Predictive | Zero | 0.990 [0.950, 1.257] | 418.078 [418.000, 418.766] | 1/3 |

The original v1 archive and its policy hashes remain available for the
earlier wall-time comparison. Its solve times exclude source export.

Across all 12 runs, no held-out split reached 0.1, 0.05 or 0.01 at an
observed checkpoint. Median final fractions across runs were 0.1456 and
0.1423 for board splits, 0.1992 and 0.2150 for range splits, and 0.2895
and 0.2944 for combined splits. Four source runs reached 0.1. None reached
0.05 or 0.01. This supports the existing production no-go decision.

V2 solve time includes source setup, training, checkpoint average fit and source export.
Certified time adds the selected split setup, policy inference and independent
verification. Earlier checkpoint evaluation overhead is excluded from these
per-checkpoint estimates. Each worker records process peak RSS, which includes
all its split evaluations and imported libraries. The native comparison
re-solves each split and uses a different timing scope, so these numbers do not
establish an end-to-end speedup. The run used arm64 macOS, PyTorch 2.16.0 and
NumPy 2.4.6 with one compute thread. Results cover synthetic single-street
games only.

## Reproduce and audit

Install the optional research dependencies and run from the repository root.
Use a new output directory for a fresh campaign.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
F=research/sequence_form/fixtures/plo4_transfer_v1.json
python -m research.discounted_deep_cfr.transfer_time_target --fixture "$F" --output /tmp/plo4-transfer-target
python -m research.discounted_deep_cfr.transfer_time_target --audit --fixture "$F"   --output /tmp/plo4-transfer-target
python -m research.discounted_deep_cfr.transfer_time_target --audit --fixture "$F"   --output research/discounted_deep_cfr/results/plo4-transfer-time-target-v2
python -m research.discounted_deep_cfr.transfer_time_target --audit --fixture "$F"   --output research/discounted_deep_cfr/results/plo4-transfer-time-target-v1
python -m unittest research.discounted_deep_cfr.test_transfer_time_target
```

The audit recomputes all 336 policy certificates and the target summary.
Network digests identify frozen weights during each run. The archive contains
policies and digests, and does not contain network checkpoints.
