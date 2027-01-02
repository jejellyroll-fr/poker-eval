# PLO4 transfer time to target

This experiment trains on the source river game and evaluates the frozen
average networks on the seven games in the transfer fixture. It records
independent sequence-form LP and OpenSpiel certificates at iterations 1, 5,
10 and 20. Both discounted and predictive variants use learned and zero
baselines, with seeds 1, 2 and 3. The [archive](results/plo4-transfer-time-target-v1/)
contains every policy, certificate, timing, configuration and the summary.

The table reports median final source exploitability divided by the initial
pot, and median solve time across the three seeds. Targets use the first
observed checkpoint and can be missed between checkpoints.

| Variant | Baseline | Source pot fraction | Solve seconds | Source hits at 0.1 |
| --- | --- | ---: | ---: | ---: |
| Discounted | Learned | 0.1238 | 1.912 | 1/3 |
| Discounted | Zero | 0.1393 | 0.778 | 1/3 |
| Predictive | Learned | 0.1302 | 2.667 | 1/3 |
| Predictive | Zero | 0.1248 | 1.145 | 1/3 |

Across all 12 runs, no held-out split reached 0.1, 0.05 or 0.01 at an
observed checkpoint. Median final fractions across runs were 0.1456 and
0.1423 for board splits, 0.1992 and 0.2150 for range splits, and 0.2895
and 0.2944 for combined splits. Four source runs reached 0.1. None reached
0.05 or 0.01. This supports the existing production no-go decision.

Solve time includes source setup, training and the checkpoint average fit.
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
python -m research.discounted_deep_cfr.transfer_time_target --audit --fixture "$F" \
  --output research/discounted_deep_cfr/results/plo4-transfer-time-target-v1
python -m unittest research.discounted_deep_cfr.test_transfer_time_target
```

The audit recomputes all 336 policy certificates and the target summary.
Network digests identify frozen weights during each run. The archive contains
policies and digests, and does not contain network checkpoints.
