# PLO4 transfer wall time to target

The [campaign](results/plo4-transfer-wall-target-v1.json.gz) measures elapsed
wall time from worker launch to each independently certified checkpoint.
Each worker trains on the same source game and evaluates one split. The clock
includes interpreter imports, setup, training, average-policy fitting, export,
certification and all earlier checkpoints for that split. Archive serialization
and the separate offline audit are excluded. This differs from the per-checkpoint
estimates in [the earlier study](transfer_time_target.md).

The campaign covers two variants, two baselines, three seeds, seven splits and
four checkpoints. All 336 exported policies match the earlier same-config
campaign by hash. All 336 certificates were recomputed in the offline audit.
The [summary](results/plo4-transfer-wall-summary-v1.json) reports per-seed
wall times and peak RSS, with median, minimum, maximum and sample count.
The reference column uses the earlier #284 clock (solve, game setup,
inference and verification) from the matching policy archive. It excludes
worker startup and earlier checkpoints. The two clocks have different scopes.

| Variant | Baseline | Source hits at 0.1 | Wall seconds, median [min, max] | #284 seconds, median [min, max] | Peak RSS MiB, median [min, max], n=3 |
| --- | --- | ---: | --- | --- | --- |
| Discounted | Learned | 1/3 | 1.422 [1.422, 1.422] | 0.983 [0.983, 0.983] | 417.328 [415.031, 418.031] |
| Discounted | Zero | 1/3 | 1.230 [1.230, 1.230] | 0.528 [0.528, 0.528] | 416.031 [415.719, 421.484] |
| Predictive | Learned | 1/3 | 1.314 [1.314, 1.314] | 1.055 [1.055, 1.055] | 418.297 [416.188, 418.688] |
| Predictive | Zero | 1/3 | 1.247 [1.247, 1.247] | 0.732 [0.732, 0.732] | 417.297 [417.156, 417.344] |

No held-out run reached 0.1 at an observed checkpoint. These measurements cover
synthetic single-street games on CPU. They do not establish a native speedup.
The existing production no-go remains in place. Peak RSS includes imported
libraries and the worker's training and evaluation. Wall times depend on the
host and can vary between runs.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
F=research/sequence_form/fixtures/plo4_transfer_v1.json
R=research/discounted_deep_cfr/results
python -m research.discounted_deep_cfr.transfer_wall_target --fixture "$F" --output /tmp/wall.json.gz
python -m research.discounted_deep_cfr.transfer_wall_target --audit --fixture "$F" --output /tmp/wall.json.gz
python -m research.discounted_deep_cfr.summarize_transfer_wall --archive /tmp/wall.json.gz --output /tmp/wall-summary.json --reference "$R/plo4-transfer-time-target-v1"
python -m research.discounted_deep_cfr.summarize_transfer_wall --archive "$R/plo4-transfer-wall-target-v1.json.gz" --output "$R/plo4-transfer-wall-summary-v1.json" --check --reference "$R/plo4-transfer-time-target-v1"
python -m unittest research.discounted_deep_cfr.test_transfer_wall_target
```

The optional reference check requires identical policy hashes. Different
numerical libraries or hardware can change floating-point results.
