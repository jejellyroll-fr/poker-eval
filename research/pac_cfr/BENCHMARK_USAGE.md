# Adaptive controller usage on PLO4

The [matrix](adaptive_usage_matrix.json.gz) records controller diagnostics
for solves that export a frozen profile. The [summary](adaptive_usage_summary.json)
includes only valid adaptive runs with independent FP64 certification.
The [counter definitions](ADAPTIVE_USAGE.md) describe the storage commit
boundary and the controller payload.

Across 24 valid adaptive runs, 97.87% to 99.47% of successful dirty-span
commits selected F64. There were 9 to 15 transitions from reduced precision
back to F64 per run. Controller block tables occupied 960 bytes per run.
This excludes pointer tables, staging, value storage and allocator overhead.
The three seed labels repeat fixed ranges per board. Each cell has one
timing repetition. These counts do not measure action-value operations or
continuous peak memory.

```sh
OPENBLAS_NUM_THREADS=1 python3 benchmarks/solver/plo4_time_to_target.py --matrix \
  --solver /path/to/pe-plo4-lane-a --certify /path/to/pe-plo4-certify \
  --spot k9_certified,a7_dry,qj_wet --methods cfr_plus,dcfr \
  --combos 512 --seeds 11,23,37 --precisions f64,fixed16,adaptive \
  --backends cpu_ref --simd-kernels scalar --threads 1 --traversals full-vector \
  --targets 500,250 --iterations 200 --interval 20 --warmups 0 --repeats 1 \
  --output /tmp/pac-usage.json
python3 research/pac_cfr/summarize_usage.py /tmp/pac-usage.json
```

Non-profile solves currently report null usage. No production precision
default changes. Checkpoint restoration begins a new diagnostic interval.
