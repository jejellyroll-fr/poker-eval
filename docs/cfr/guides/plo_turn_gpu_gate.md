# PLO turn GPU decision

Issue #285, phase C. The CPU turn terminal is the workload measured here.
It filters each private range for each river and evaluates the resulting
terminal. The terminal includes the existing CPU sweep where selected.
The profile groups sweep and evaluation time together. It does not isolate
hand ranking, memory bandwidth or a GPU kernel.

## Available paths

The existing Metal adapter implements regret and strategy updates. It has no
terminal evaluator capability. The CUDA adapter has batched Omaha evaluation
when built with CUDA, but a hand-rank batch alone does not implement the
blocker-aware turn terminal. On the measured Apple M5, Metal is available,
CUDA and its toolkit are unavailable, and Metal uses FP32 arithmetic.
The Metal CFR benchmark measures synthetic update batches and includes
backend initialization, persistent and transient buffers and parity errors.
Its timings cannot be used as a PLO turn terminal speedup.

## Measured CPU baseline

The Release build ran on an Apple M5 with 16 GiB unified memory. Each row
uses three serial repetitions. Times are medians in seconds and RSS is the
process peak. The terminal includes the existing sweep where applicable.

| Variant | Combos per player | Turn | Filter | Terminal | Peak RSS MiB |
|---|---:|---:|---:|---:|---:|
| PLO4 | 1,000 | 1.215 | 0.000164 | 1.215 | 8.1 |
| PLO4 | 10,000 | 2.595 | 0.002346 | 2.593 | 17.4 |
| PLO4 | 50,000 | 32.226 | 0.196196 | 32.030 | 39.5 |
| PLO5 | 1,994 | 15.295 | 0.000493 | 15.295 | 6.8 |
| PLO6 | 2,091 | 12.373 | 0.000404 | 12.372 | 6.8 |

All five runs reported stable fingerprints across repetitions. The raw
outputs and the separate quick Metal update probe are in
[the profile directory](../../../benchmarks/profiles/issue-285-gpu-gate/).
The quick probe uses synthetic updates with FP32 Metal storage and arithmetic
against an FP64 CPU update reference. It is not a matched terminal benchmark.

## Decision

Keep the CPU turn terminal. A GPU port of the regret update does not address
the measured terminal cost. A GPU terminal remains an unmeasured candidate.
Before enabling one, implement the same weighted, blocker-aware workload on
both devices, compare values against the CPU oracle, and include packing,
dispatch, synchronization, readback and initialization in end-to-end times.
Compare at matched precision and quality, and measure complete solve and
verification separately. The current evidence supplies no GPU speedup claim.

## Reproduce

Build in Release with `pe-omaha-turn-bench` and `pe-metal-cfr-bench` enabled.
Run the binaries from the build directory, one configuration per process.

```sh
./tools/pe-omaha-turn-bench --holes 4 --combos 1000 --profile --repetitions 3
./tools/pe-omaha-turn-bench --holes 4 --combos 10000 --profile --repetitions 3
./tools/pe-omaha-turn-bench --holes 4 --combos 50000 --profile --repetitions 3
./tools/pe-omaha-turn-bench --holes 5 --combos 1994 --profile --repetitions 3
./tools/pe-omaha-turn-bench --holes 6 --combos 2091 --profile --repetitions 3
./tools/pe-metal-cfr-bench --quick
```

The generated ranges are deterministic weighted ranges on the benchmark
board. Above the deduplication limit, repeated combos are possible. They
are not full-range solver or certification measurements. Timings are
host-specific and phase medians may be taken from different repetitions,
so small negative unaccounted times can occur.
