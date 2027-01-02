# PLO4 turn paired target campaign, 2 January 2027

The [raw campaign](pe_plo4_time_to_target_turn_paired_20270102.json) records
five turn boards, three methods and three matched range seeds. Each run uses
64 sampled combos per range, FP64, 100 iterations and a checkpoint every 10
iterations. The lane enumerates the legal river runouts and reports exact BR
for the sampled game. This is not a full-range certificate or an independent
second BR implementation.

| Target, % of initial pot | CFR | CFR+ | DCFR |
| --- | ---: | ---: | ---: |
| 0.1% | 0/15 | 6/15 | 0/15 |
| 0.05% | 0/15 | 0/15 | 0/15 |
| 0.01% | 0/15 | 0/15 | 0/15 |

Hits are first observed checkpoints. Unreached targets are censored at the
last checkpoint. The report retains solve, BR and elapsed times, checkpoint
brackets, memory, game identities and per-seed uncertainty. These measurements
are specific to the sampled games and the recorded Apple M5 host. They do not
establish a full-range ranking.

The solver was built from `5236974b5128bb5b2bcf7c7160d06155b7d90d7a` in Release
mode with tests, examples, bindings, GPU and OpenMP disabled. Its binary SHA-256
is recorded in the JSON environment. From that source revision, reproduce with

```sh
cmake -S . -B /tmp/plo4-turn-build -DCMAKE_BUILD_TYPE=Release \
  -DBUILD_TESTS=OFF -DBUILD_EXAMPLES=OFF -DBUILD_BINDINGS=OFF \
  -DBUILD_GPU=OFF -DENABLE_OPENMP=OFF
cmake --build /tmp/plo4-turn-build --target pe-plo4-lane-a --parallel 8
python3 benchmarks/solver/plo4_time_to_target.py \
  --solver /tmp/plo4-turn-build/tools/pe-plo4-lane-a \
  --spot k9_certified_turn,a7_dry_turn,qj_wet_turn,77_paired_turn,t9_coordinated_turn \
  --methods cfr,cfr_plus,dcfr --combos 64 --iterations 100 --interval 10 \
  --fixed-horizon --seeds 11,23,37 --output /tmp/plo4-turn-paired.json
```

## Extended horizon

The [1,000-iteration campaign](pe_plo4_time_to_target_turn_1000_20270102.json)
uses the same boards, methods, range seeds and 64-combo sample size. It records
checkpoints every 50 iterations, including 100, 250, 500 and 1,000. The
50-iteration spacing gives coarser crossing brackets than the short campaign.

| Target, % of initial pot | CFR | CFR+ | DCFR |
| --- | ---: | ---: | ---: |
| 0.1% | 14/15 | 15/15 | 15/15 |
| 0.05% | 7/15 | 15/15 | 9/15 |
| 0.01% | 0/15 | 15/15 | 0/15 |

Each count is a first observed hit across five boards and three seeds. The
remaining runs are censored at 1,000 iterations. The report retains individual
brackets and times. These results do not establish full-range convergence.

To reproduce, use the same build command and replace `--iterations 100` with
`--iterations 1000`, `--interval 10` with `--interval 50`, and the output path
with a new file.
