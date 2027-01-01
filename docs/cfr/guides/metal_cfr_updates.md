# Metal CFR+/DCFR updates (issue #631)

The Metal regret adapter now covers the update semantics the CPU solver uses
for CFR+ and DCFR, not only vanilla atomic add. The tree walk, terminal
evaluation and traversal stay on the CPU; only the per-slot fused update and
ragged regret matching run on the device. The backend remains experimental and
opt-in.

## Contract

* `include/poker_eval/gpu/pe_regret_metal.h` gains
  `pe_regret_metal_apply_cfr_updates`, `pe_regret_metal_create_with_options`,
  `pe_regret_metal_get_info`, `pe_regret_metal_get_metrics` and
  `pe_regret_metal_reset_metrics`.
* The fused kernel `pe_apply_cfr_update_kernel` applies optional asymmetric
  DCFR discounting (`discount_positive`, `discount_negative`), optional CFR+
  clipping at zero, the raw regret delta and `average_scale` in one dispatch.
* `pe_gpu_update_pack_build_raw` prepares raw per-slot deltas for supported
  configurations. When a batch contains duplicate slots it returns 1 and the
  compute adapter falls back to the existing effective-add path.
* `pe_compute_metal_support` refuses unsupported combinations explicitly with
  a reason: exponential policy, legacy-exp/linear/predictive-plus/
  predictive-discounted-plus/WOP/VAD regret modes and importance averaging.
* Declared precision is `f32-strategy+f32-updates`; Metal storage and
  arithmetic are F32, and `pe_compute_metal_native_fp64_supported()` always
  returns 0. The CPU reference stays `f32-strategy+f64-updates`.
* `pe_compute_config_t.metal_reuse_buffers` selects persistent cached Metal
  input/state buffers when set to 1; zero keeps per-dispatch allocation. It is
  not enabled by default, and solver selection of Metal still requires the
  explicit `PE_COMPUTE_METAL` update backend (the runtime recommendation loop
  only promotes a GPU backend with `PE_CAP_GPU_TERMINAL_EVAL`, which Metal
  does not advertise).
* The runtime parity gate for Metal now validates CFR+ with delayed-linear
  averaging and DCFR with power averaging in addition to the vanilla check
  before it opens `PE_CAP_GPU_REGRET_UPDATE`.
* `include/poker_eval/gpu/pe_compute_metal_diag.h` exposes read-only device,
  precision and phase metrics for the probe without leaking Objective-C types
  into the compute port.

### Counters and memory accounting

Metrics record compilation time, warm-up dispatch, setup (buffer wrap/copy),
dispatch (`commit` to `waitUntilCompleted`), write-back, sync calls,
dispatches, synchronizations, failed/fallback dispatches and transfer bytes.
Mapped `newBufferWithBytesNoCopy` buffers alias caller pages and are reported
separately as persistent `mapped_bytes` or transient
`peak_transient_mapped_bytes`; they are not added to `owned_buffer_bytes` or
`unique_resident_bytes`, so unified memory is not counted twice. Transient
mode reports peak owned/transient allocations with zero persistent ownership;
persistent mode reports the cached owned bytes and zero transient allocations.
The probe derives `host_pack_seconds` as timed wall minus those device phases,
so the host pack/validation cost is visible too.

## Verification

* `test_compute_metal_contract` runs on every platform: support refusal checks,
  precision declaration, negative create path when no Metal device is present,
  and, on a Metal host, seven device cases against `cpu_ref` covering vanilla,
  CFR+ delayed-linear, DCFR fixed and HS15, linear/quadratic averaging,
  transient and persistent contexts, and duplicate-slot fallback.
* `pe_metal_cfr_parity` runs the quick probe and validates schema, explicit
  refusal entries, CPU parity tolerances, per-backend error bounds, dispatch
  and sync counters, phase/memory accounting and crossover rows. It skips with
  code 77 when no Metal device is available.
* Existing `test_compute_regret_gpu` still passes with `metal matched cpu_ref`.

## Same-host measurement

The published report is
`docs/cfr/research/metal_cfr_updates_benchmark.json`, produced by:

```sh
python3 benchmarks/solver/bench_metal_cfr.py \
  --bench build/tools/pe-metal-cfr-bench \
  --build-dir build \
  --out docs/cfr/research/metal_cfr_updates_benchmark.json \
  --iterations 8 --crossover-iterations 4
```

Host and build of the published run: Apple M5, macOS 27.0.1 (Darwin 27.0.0,
`arm64`, 10 CPUs), Apple LLVM 21.0.0, Release build, Metal device reports
unified memory with a 16384-byte page size. Context compilation took 0.873 ms.
The main workload has 32 infosets x 5 actions x 256 combos = 40,960 slots,
8 iterations, deterministic deltas and initial regrets/averages; timings are
the median over timed iterations 2-8, with iteration 1 kept as warm-up.
Each backend starts from identical storage values, and CPU/GPU results are
compared after the same iterations.

### Main workload (40,960 slots, 8 iterations)

| Mode | Backend | Median update (ms) | Max regret err | Max avg err | Max frozen-policy err |
|---|---|---:|---:|---:|---:|
| CFR+ (delayed linear) | CPU REF FP64 | 0.116 | 0 | 0 | 0 |
| CFR+ | CPU REF NEON | 0.123 | 0 | 0 | 0 |
| CFR+ | CPU_PAR 4 threads | 0.149 | 0 | 0 | 0 |
| CFR+ | Metal transient | 0.861 | 0 | 0 | 1.49e-8 |
| CFR+ | Metal persistent | 0.858 | 0 | 0 | 1.49e-8 |
| DCFR (power averaging) | CPU REF FP64 | 0.103 | 0 | 0 | 0 |
| DCFR | CPU REF NEON | 0.103 | 2.22e-16 | 0 | 0 |
| DCFR | CPU_PAR 4 threads | 0.059 | 2.22e-16 | 0 | 0 |
| DCFR | Metal transient | 0.695 | 1.86e-7 | 3.95e-8 | 2.98e-8 |
| DCFR | Metal persistent | 0.552 | 1.86e-7 | 3.95e-8 | 2.98e-8 |

Frozen policies are regret-matching outputs computed from the final regrets
after the same eight iterations. Persistent buffering leaves the CFR+ median
update roughly level with transient (0.858 ms vs 0.861 ms) and lowers DCFR
from 0.695 ms to 0.552 ms; both Metal paths remain slower than the CPU
controls. The report records persistent-vs-CPU-REF speedups of 0.135x for CFR+
and 0.187x for DCFR on the main workload. Timings are noisy; the artifact is
evidence, not a CI threshold.

### Phases, sync, warm-up and memory

For CFR+ persistent over the 7 timed dispatches: host pack 4.175 ms total,
setup 0.274 ms, dispatch 1.732 ms, write-back ~0.001 ms, sync ~0, with 7
dispatches, 7 synchronizations and 7 sync calls. Warm-up took 2.44 ms and
compilation 0.873 ms. Transient mode has higher setup (0.872 ms) and host pack
cost (5.096 ms total) because buffers are reallocated each dispatch.

Host storage for 40,960 slots is 1,050,544 bytes. Persistent Metal owns
491,520 bytes of cached input buffers and aliases 327,680 bytes of caller
pages with no-copy mapped state buffers; `unique_resident_bytes` is 492,384
bytes (context plus owned buffers) and does not add the mapped aliases again.
Transient mode owns 0 persistent bytes, peaks at 491,520 transient owned bytes
and 327,680 transient mapped alias bytes, with 864 unique resident bytes for
the context. Device-to-host write-back is 0 for the mapped persistent state;
the 3,440,640 host-to-device bytes are the cached input deltas copied over the
7 timed dispatches.

### Crossover

The probe measures sizes 2,560, 10,240, 40,960 and 163,840 slots for both
modes. No crossover was observed in the tested range: persistent Metal ranges
from about 48x slower than CPU REF at 2,560 slots to 16x slower at 163,840
slots for CFR+ (DCFR ranges from 59x to 8.4x). Metal's fixed dispatch and
host-pack cost dominate at these sizes, while the CPU update loop is already
sub-millisecond. The report's summary records `crossover_slots_vs_cpu_ref_fp64`
and `crossover_slots_vs_cpu_par_4` as `null` for both modes.

## Decision

**No-go for enabling Metal updates by default on this host; keep the prototype
experimental and opt-in.** Parity is verified within the documented error
budget for CFR+ and DCFR, including frozen policies and duplicate-slot
fallback, but the persistent Metal path does not demonstrate a useful
end-to-end update gain: it is slower than CPU FP64, NEON and 4-thread CPU_PAR
at every measured size. The decision rule requires both parity and a measured
gain over the CPU controls before changing the default. The host-pack copy and
per-dispatch Metal synchronization overhead are the measured bottlenecks;
removing them (for example a resident device storage format that avoids the
F64-to-F32 host pack every iteration) would need a new benchmark before
revisiting the decision.

## Rebuild checks

```sh
cmake -S . -B build
cmake --build build --target test_compute_metal_contract pe-metal-cfr-bench \
  pe-plo4-mass-bench
ctest --test-dir build -R 'test_compute_metal_contract|pe_metal_cfr_parity' \
  --output-on-failure
```
