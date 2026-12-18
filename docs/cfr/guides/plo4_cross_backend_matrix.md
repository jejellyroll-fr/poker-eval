# PLO4 cross-backend execution matrix (issue #627)

`benchmarks/solver/plo4_time_to_target.py --matrix` extends the #284
time-to-target probe with a versioned per-cell comparison matrix.  The matrix
keeps the declared heads-up PLO4 river game fixed, runs each configuration with
the same seed, stopping rule, checkpoint interval and precision policy, freezes
the resulting average policy, and measures independent CPU FP64 best responses
with `pe-plo4-certify`.  Timings are evidence, not blocking CI thresholds.

The published report schema is `pe-plo4-cross-backend-matrix/v1`.  It carries
the hardware and build metadata, exact CLI flags, reproducible command
templates with range-generation metadata, per-cell requested/actual
implementations, warm-ups, repeats, dispersion, game hashes, independent
certificate data, resource usage and ranking exclusions.

## CLI and axes

```sh
python3 benchmarks/solver/plo4_time_to_target.py --matrix \
  --solver build/tools/pe-plo4-lane-a \
  --certify build/tools/pe-plo4-certify \
  --repo . \
  --spot k9_certified \
  --methods cfr,cfr_plus,dcfr,dcfr_hs15,dcfr_hs30 \
  --backends cpu_ref,metal,cuda \
  --simd-kernels scalar,neon,avx2,avx512 \
  --precisions f64,f32,fixed16 \
  --widths 8 \
  --targets 3000 \
  --iterations 128 --interval 16 \
  --seeds 11 \
  --warmups 1 --repeats 3 \
  --memory-budget-mib 256 \
  --compute-bench build/bin/bench_pe_compute \
  --output docs/cfr/research/plo4_cross_backend_matrix.json
```

The axes are:

* **algorithm/schedule** — `--methods`, starting with `cfr`, `cfr_plus`,
  `dcfr`, `dcfr_hs15` and `dcfr_hs30`; sampled solvers are outside this lane;
* **traversal** — `--traversals`; `pe-plo4-lane-a` supports deterministic
  `full-vector` traversal only, and other traversals are unsupported cells;
* **backend** — `--backends`: `cpu_ref`, `cpu_par`, `metal`, `cuda`, `hip`,
  `opencl`;
* **kernel/ISA** — `--simd-kernels`: `scalar`, `auto`, `neon`, `avx2`,
  `avx512`;
* **threads** — `--threads`;
* **precision** — `--precisions`: `f64`, `f32`, `mixed`, `fixed16`,
  `adaptive`, plus `--precision-error-budget` for adaptive runs;
* **game size** — `--widths` or `--combos`; deterministic ranges are generated
  from the board's 47-card deck with fixed coprime strides and recorded in
  `cell.range_spec` and `cell.commands.range_generator`.

Each comparison group gets a CPU FP64 scalar single-thread reference cell even
when the requested axes omit it.  `--warmups` runs unmeasured solves before the
measured repeats; `--repeats` produces medians, ranges and sample standard
deviations.  `--compute-bench` adds a separate dense-kernel throughput section
that never feeds the certified ranking.

## Supported and refused cells

`pe-plo4-lane-a` exposes the CPU reference path and selectable SIMD kernels.
Every other backend is recorded as `status: "unsupported"` with a reason,
without substituting another implementation:

* `cpu_par`: the certified lane A driver exposes one CPU thread only
  (`cpu_threads=1`) and has no parallel backend selector;
* `metal`: the #631 Metal update prototype is experimental, opt-in and a no-go
  for default use; it is not wired into the lane A frozen-profile path;
* `cuda`: the #239 prototype is not implemented or wired into this path;
* `hip`: no HIP backend is available in this build;
* `opencl`: no certified OpenCL frozen-profile solver path is exposed.

An explicit ISA that the build or host does not support (for example AVX2 or
AVX-512 on the published arm64 build) is also recorded as unsupported with the
probe's exact reason.  A requested `auto` kernel must match the probed kernel;
an explicit kernel or precision that differs from the solver report is rejected
as `silent_kernel_fallback` or `precision_mismatch` instead of being ranked.
The report records requested and actual backend, kernel, threads, storage
precision, solver precision (`f32-strategy+f64-updates`) and certificate
quantization per cell, plus solve, best-response and certification phases.

## Ranking and gates

The ranking metric is the median certified end-to-end time: solver process wall
time plus independent certification wall time.  Solve-only, BR-only, transfer,
synchronization and memory fields stay beside it.  A cell is excluded from the
ranking when any of these checks fails:

* target not reached, or fixed-horizon mode with no target;
* independent `pe-plo4-certify` verdict is not `certified`/converged, or the
  certificate disagrees with the lane report;
* parity against the CPU FP64 reference fails the predeclared #355 tolerance:
  `|actual - reference| <= 1e-6 + 1e-6 * max(|actual|, |reference|)` on both
  exploitability in mbb/game and NashConv in chips;
* tree hash or ordered range hashes change inside a comparison group;
* peak RSS is unavailable or exceeds the declared memory gate (default
  256 MiB from #285), or solver-managed storage exceeds it;
* more than one acceleration axis differs from the reference (one-factor
  comparison only);
* the cell is unsupported, failed, or produced no successful repeat.

On Windows `pe-plo4-lane-a` reports `peak_rss_bytes: null`; the matrix harness
then records the child process peak working set through PSAPI and identifies it
with `peak_rss_source: "windows_psapi"` instead of dropping the memory gate.

Excluded cells retain all raw evidence and reasons under `ranking.groups[].excluded`
and `cells[].invalid_reasons`.  The report's `summary` and `comparisons` only
list eligible winners and one-axis speedups, so an invalid fast cell cannot win.
Records carry hashes, stop cause, resource and verification fields compatible
with feeding #351 history and #361 selection.

## Verification (CPU-only tests)

* `pe_plo4_cross_backend_matrix_contract` runs
  `benchmarks/solver/test_plo4_cross_backend_matrix.py`: unsupported devices and
  kernels, forced fallback, precision/thread mismatch, predeclared parity
  failure, missed targets, changed game hashes, and exclusion of invalid fast
  cells from rankings.
* `pe_plo4_cross_backend_matrix_cli` runs
  `benchmarks/solver/check_plo4_cross_backend_matrix.py`: real lane A and
  certifier on the tiny deterministic fixture with `cpu_ref` and unsupported
  `metal`, checks the schema, range placeholders, independent certificate and
  ranked winner without asserting wall-clock thresholds.
* `pe-plo4-lane-a` and `pe-plo4-certify` accept `--range0 @PATH` and
  `--range1 @PATH` so wide ranges do not hit command-line length limits.

## Same-host published measurements

Both reports were generated on the same Apple M5 host (`arm64`, 10 logical
CPUs, macOS 27/Darwin 27.0.0, Release build, Python 3.9.6) from the worktree
built on commit `7539a7c9`.  Noisy timings are kept outside blocking CI.

### Tiny deterministic fixture

Published artifact: `docs/cfr/research/plo4_cross_backend_matrix.json`.
Command used the five core algorithms, `cpu_ref` only, kernels
`scalar,neon,avx2,avx512`, precisions `f64,f32,fixed16`, width 8, target
`3000 mbb/game`, 128 iterations with a 16-iteration checkpoint interval, one
warm-up and three measured repeats, plus the separate `bench_pe_compute` probe.

* 60 cells: 30 measured, 20 valid, 10 invalid (fixed16 parity failures), 30
  unsupported (AVX2 and AVX-512 not compiled in this arm64 build).
* All five algorithms reached the target and passed independent certification
  and #355 parity for `f64` and `f32`; `neon f32` cells are measured but
  excluded as multi-axis comparisons.
* Fixed16 cells were measured and certified, but their exploitability differed
  from the CPU FP64 reference beyond the predeclared tolerance (for example
  `dcfr_hs15` 1909.2 vs 1904.8 mbb/game), so all were excluded from ranking.
  The median peak RSS was about 7.4 MiB and storage 0.005-0.007 MiB.

| algorithm | reference scalar f64 end-to-end | eligible winner | speedup |
|---|---:|---|---:|
| cfr | 0.0365 s | scalar f32 0.0328 s | 1.111x |
| cfr+ | 0.0303 s | scalar f32 0.0298 s | 1.016x |
| dcfr | 0.0285 s | reference scalar f64 | 1.000x |
| dcfr hs15 | 0.0289 s | reference scalar f64 | 1.000x |
| dcfr hs30 | 0.0323 s | scalar f32 0.0316 s | 1.022x |

The differences are sub-millisecond on short runs and are not a claim of a
SIMD wall-clock win.  The separate dense-kernel throughput probe likewise
showed `apply_update_batch` around `3.625 ns/element` for scalar and
`3.798 ns/element` for NEON on the same host, so kernel throughput is reported
separately from certified end-to-end results.

### #626 width cases under the #285 gate

Published artifact: `docs/cfr/research/plo4_cross_backend_matrix_scale.json`.
This run used `cfr_plus,dcfr_hs30`, kernels `scalar,neon`, precision `f64`,
widths `1024,4096,19000`, target `9000 mbb/game`, 4 iterations with a
4-iteration checkpoint interval, one warm-up, one repeat and the 256 MiB memory
gate.

* All 12 cells were measured, reached the target, passed independent
  certification and #355 parity; all valid within the 256 MiB gate.
* Exploitability after 4 iterations was about 5460/4774 mbb/game at width 1024,
  5411/4752 at 4096 and 5414/4766 at 19000 for CFR+/DCFR HS30 respectively.
* Peak RSS rose from about 13 MiB at 1024 to about 81 MiB at 19000; solver
  storage rose from 0.5 MiB to 8.0 MiB.  Certification took about 0.3 s,
  1.1-1.4 s and 5.7-6.1 s at the three widths respectively.
* Certified end-to-end medians at 19000 were 13.36 s (CFR+ scalar) vs 13.43 s
  (CFR+ NEON), and 13.86 s (DCFR HS30 scalar) vs 14.49 s (DCFR HS30 NEON).
  Scalar won five of six size/method groups; the differences are within short
  run noise and do not justify changing the default kernel.

## Decision

Keep the deterministic CPU scalar reference as the default.  SIMD selection
remains an explicit selectable option, and no GPU or parallel CPU backend is
claimed for certified end-to-end results until it is exposed by the lane with
frozen-profile certification and parity evidence.  The matrix schema and
artifacts are ready to feed the #351 regression history and #361 selection
logic.
