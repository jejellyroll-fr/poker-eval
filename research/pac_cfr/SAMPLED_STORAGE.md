# Checkpoint-sampled storage for PAC-CFR

The [new matrix](sampled_matrix.json.gz) repeats the matched-quality experiment
with storage attribution captured while the solver is live. The
[summary](sampled_summary.json) reports both final storage and the maximum
observed at exact BR checkpoints and the final query. This is a lower bound
on the continuous high-water mark of the storage report. It excludes
transient allocations between checkpoints and memory owned outside the
storage adapter. The report includes estimated allocator overhead. Process
peak RSS is reported separately.

On Apple M5, the 108 cells yielded 24 valid adaptive/F64 pairs in eight
groups. The sampled storage peak was about 88% larger for adaptive in those
groups. Median end-to-end speed ratios ranged from 0.918x to 0.944x.
Neither performance target was met. The 36 fixed16 cells were excluded.
The three seed labels repeat the same fixed ranges per board. Each cell has
one timing repetition. These measurements do not establish full-deck results.

All 24 valid adaptive cells ended with 20 F64 blocks and no reduced-tier
blocks. The final cumulative promotion counts ranged from 9 to 15. Tier
counts describe residency at a checkpoint. They do not measure the fraction
of update operations that fell back to F64. Controller metadata is included
in storage accounting but its allocation is not reported separately here.
Continuous peak tracking, per-update fallback frequency and isolated
controller overhead remain open.

The run used base revision `de502670` with the source changes in this patch.
The built source blobs were `ca30063d47d4c42bc31f719cb83cf5d5ef5f445b`
for `src/solver/domain/solver.c` and
`613fad2cf177526b507cc74e39afc3119902cd07` for
`tools/pe_plo4_lane_a.c`. Build the `pe-plo4-lane-a` and
`pe-plo4-certify` targets in Release mode, then run

```sh
OPENBLAS_NUM_THREADS=1 python3 benchmarks/solver/plo4_time_to_target.py --matrix \
  --solver /path/to/pe-plo4-lane-a --certify /path/to/pe-plo4-certify \
  --spot k9_certified,a7_dry,qj_wet --methods cfr_plus,dcfr \
  --combos 512 --seeds 11,23,37 --precisions f64,fixed16,adaptive \
  --backends cpu_ref --simd-kernels scalar --threads 1 --traversals full-vector \
  --targets 500,250 --iterations 200 --interval 20 --warmups 0 --repeats 1 \
  --output /tmp/pac-sampled.json
python3 research/pac_cfr/summarize_matrix.py /tmp/pac-sampled.json
```

The independent CPU FP64 best response and parity gates remain in force.
No production precision defaults changed. The historical matrix and summary
remain available in [MATCHED_PRECISION.md](MATCHED_PRECISION.md).
