# PLO4 river time to quality

The accompanying JSON is a machine-specific experiment for issue #284.
It preserves the full checkpoint histories and range hashes. It is not a
replacement for the historical benchmark baselines.

The campaign used three boards, 128 sampled combos per seat, seeds 11, 23
and 37, and 1,000 iterations with exact BR measurements every 100
iterations. Methods were CFR, fixed DCFR and HS-DCFR(30). The game uses
the lane's single-size betting tree and declared pot and stack for each
spot. The exact BR applies to each sampled range, not the full PLO4 range.
The host was an Apple M5 arm64 with 10 physical and 10 logical cores.
The lane used one CPU thread. The C executable was built from revision
07f35909 with CMake and tests and examples disabled. Its SHA-256 is
recorded in the JSON environment section.

## Reproduce

```sh
cmake -S . -B /tmp/poker-build-284 -DBUILD_TESTS=OFF -DBUILD_EXAMPLES=OFF
cmake --build /tmp/poker-build-284 --target pe-plo4-lane-a
python3 benchmarks/solver/plo4_time_to_target.py \
  --solver /tmp/poker-build-284/tools/pe-plo4-lane-a \
  --spot k9_certified,a7_dry,qj_wet --methods cfr,dcfr,dcfr_hs30 \
  --seeds 11,23,37 --combos 128 --fixed-horizon \
  --iterations 1000 --interval 100 --output /tmp/issue284-replay.json
```

## Measured target coverage

The target is half NashConv divided by the initial pot, expressed as a
percentage. Counts below are seeds reaching each target within the
checkpoint horizon.

| Spot | Method | 0.1% | 0.05% | 0.01% |
| --- | --- | ---: | ---: | ---: |
| K9 | CFR | 0/3 | 0/3 | 0/3 |
| K9 | DCFR | 1/3 | 0/3 | 0/3 |
| K9 | HS-DCFR(30) | 3/3 | 0/3 | 0/3 |
| A7 | CFR | 3/3 | 0/3 | 0/3 |
| A7 | DCFR | 3/3 | 0/3 | 0/3 |
| A7 | HS-DCFR(30) | 3/3 | 3/3 | 0/3 |
| QJ | CFR | 0/3 | 0/3 | 0/3 |
| QJ | DCFR | 0/3 | 0/3 | 0/3 |
| QJ | HS-DCFR(30) | 3/3 | 0/3 | 0/3 |

The JSON reports the first measured checkpoint below each target, the last
above it, solve and BR time, total process time, peak RSS and managed
storage. The timing summary includes reached seeds only. Partial coverage
and censored runs must be considered when interpreting it. Checkpoint
times include BR but exclude process startup and report serialization.
This bounded run supplies no full-range, PLO5/PLO6 or vendor comparison.
