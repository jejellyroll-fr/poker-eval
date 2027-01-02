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
The [summary](results/plo4-transfer-wall-summary-v1.json) reports medians of
observed hits only, with censored counts and peak process RSS in bytes.

| Variant | Baseline | Median source final pot fraction | Source hits at 0.1 | Wall seconds on hits |
| --- | --- | ---: | ---: | ---: |
| Discounted | Learned | 0.1238 | 1/3 | 1.422 |
| Discounted | Zero | 0.1393 | 1/3 | 1.230 |
| Predictive | Learned | 0.1302 | 1/3 | 1.314 |
| Predictive | Zero | 0.1248 | 1/3 | 1.247 |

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
python -m research.discounted_deep_cfr.transfer_wall_target --audit --fixture "$F" --output "$R/plo4-transfer-wall-target-v1.json.gz"
python -m research.discounted_deep_cfr.summarize_transfer_wall --archive "$R/plo4-transfer-wall-target-v1.json.gz" --output "$R/plo4-transfer-wall-summary-v1.json" --check --reference "$R/plo4-transfer-time-target-v1"
python -m unittest research.discounted_deep_cfr.test_transfer_wall_target
```

The optional reference check requires identical policy hashes. Different
numerical libraries or hardware can change floating-point results.
