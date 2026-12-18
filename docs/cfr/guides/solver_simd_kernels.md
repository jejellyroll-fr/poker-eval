# Solver SIMD kernels (issue #628)

Dense CPU solver operations can select an explicit SIMD kernel or let the
solver pick the widest available one. The scalar path is the deterministic
reference; vector paths preserve the same update semantics and use the scalar
path for counts that do not fill a vector. CPU/OS capability detection is
cached after the first probe, so dense operations do not execute
CPUID/XGETBV on every call.

## Contract

`include/poker_eval/solver/pe_compute_simd.h` exports:

* `pe_simd_kernel_t`: `AUTO`, `SCALAR`, `NEON`, `AVX2`, `AVX512`;
* `pe_simd_kernel_parse`, `pe_simd_kernel_name`,
  `pe_simd_kernel_precision`;
* `pe_simd_kernel_available`, `pe_simd_kernel_resolve`,
  `pe_simd_kernel_probe`;
* dense kernels: positive sum, regret matching, uniform CFR+ update,
  weighted DCFR update, double sum, dot and axpy.

Selection is explicit in the execution configuration
(`pe_execution_config_t.simd_kernel`) and propagated to
`pe_compute_config_t.simd_kernel`. `pe_plan_resolve` records the concrete
resolved kernel in `pe_execution_plan_t.simd_kernel`. A forced ISA that is not
compiled, not supported by the host CPU, or not enabled by the OS makes the
plan fail with an unavailable diagnostic before execution; adapter creation
rechecks the same rule. `AUTO` prefers AVX-512, then AVX2, then NEON, and
falls back to scalar when no vector kernel is available. Generic builds
without optional ISA support still run scalar.

The recorded numerical contract is `f32-strategy+f64-updates`: the compute
port stores strategy rows in F32 and regrets, averages, values and reductions
in F64. The scalar path is the deterministic oracle for both. Vector
reductions can change summation order, so differential tests use tolerances
for F32 sums and F64 reductions; exact update semantics, clamping, tails,
unaligned buffers, zero-positive regret-matching fallback and strictly
negative zero handling (`-0.0` is not `< 0.0`) are preserved.

Input validation, masks, locked strategies, traversal order and the update
batch order remain owned by their existing layers. The kernels only replace
the dense arithmetic inside the CPU adapters.

## CLI and reporting

`pe-plo4-lane-a` accepts `--simd-kernel auto|scalar|neon|avx2|avx512` and
`--list-simd-kernels`. Its report records `solver_kernel`,
`solver_precision` and `cpu_threads`. `mpf_run_with_metrics` accepts the same
`--simd-kernel` option and prints the kernel, precision and thread count in
`v3_runtime=` and `lane_b_runtime=` (and in the Lane B benchmark JSON).
`bench_pe_compute` accepts `--simd-kernel`, `--threads`, `--quick` and
`--no-terminal`; it prints the resolved kernel metadata on stderr.

## Verification

Two CTest entries cover this work:

* `test_pe_compute_simd` checks parsing, resolution, probe and plan
  rejection; runs every dense operation for all available kernels against the
  scalar reference with unaligned buffers, tails and counts from 1 to 65;
  checks extreme legal weights, negative zero, full CFR+ and DCFR SoA update
  batches with multiple infosets, ragged strategy batches, and that
  unavailable kernels fail without writing output.
* `pe_plo4_compute_simd_parity` runs lane A on the published PLO4 multi-size
  fixture with `scalar` and `auto`, certifies both frozen profiles
  independently with `pe-plo4-certify`, checks tree/range hashes and metrics
  agree within tolerance, checks refusal of an unavailable forced ISA and a
  bad kernel name, and checks `mpf_run_with_metrics` runtime metadata.

Per-ISA status:

| ISA | Compilation | Runtime check | Differential verification |
|-----|-------------|---------------|---------------------------|
| scalar | always | always | verified on every host |
| NEON | AArch64 | AArch64 host | verified on the Apple arm64 host used for the published run |
| AVX2 | x86-64 GCC/Clang multi-version target attributes, or builds that enable `__AVX2__` | CPUID + OSXSAVE/XCR0 YMM state check on GCC/Clang and MSVC | executed automatically by `test_pe_compute_simd` on hosts that report AVX2; unavailable/not measured on the arm64 run |
| AVX-512 | x86-64 GCC/Clang multi-version target attributes (`avx512f`), or builds that enable `__AVX512F__` | CPUID AVX-512F + OSXSAVE/XCR0 ZMM/opmask state check on GCC/Clang and MSVC | executed automatically by `test_pe_compute_simd` on hosts that report it; unavailable/not measured on the arm64 run |

Unavailable ISAs report a precise reason (for example `AVX2 is not compiled in
this build` on arm64, or `host CPU/OS does not support AVX-512`). No
unavailable ISA can become a default; `AUTO` only selects a kernel that passed
the compile-time and CPU/OS checks.

## Same-host measurements

The published report is
`docs/cfr/research/plo4_solver_simd_benchmark.json`, produced by:

```sh
python3 benchmarks/solver/bench_compute_simd.py \
  --bench build/bin/bench_pe_compute \
  --lane-a build/tools/pe-plo4-lane-a \
  --certify build/tools/pe-plo4-certify \
  --repo . --repeats 3 --parallel-threads 4 \
  --out docs/cfr/research/plo4_solver_simd_benchmark.json
```

Host of the published run: Apple Silicon (`Darwin`, `arm64`, 10 logical CPUs),
selected kernel `neon`, precision `f32-strategy+f64-updates`. The report
separates the single-thread microbenchmark, the 4-thread CPU_PAR comparison
and the certified lane A time-to-target:

* Single-thread CPU_REF microbenchmark (quick dense workload, median of
  interleaved scalar/SIMD runs): geometric mean `0.992x` across the measured
  strategy/update rows (`apply_update_batch` `0.965x`; the two
  `strategy_batch` rows were `0.974x` and `1.039x`). On this Apple arm64 host
  the NEON update path does not show a clear microbenchmark gain; the rows run
  on one CPU_REF thread, so parallel scaling is excluded by construction.
* Parallel comparison (CPU_PAR, 4 threads, same workload): geometric mean
  `0.987x`; the short batched workload does not show a kernel gain over the
  thread scheduling cost, and the report keeps this separate from the
  single-thread result.
* Certified time-to-target on the deterministic 32-combo PLO4 river fixture
  with target `700 mbb/game` and a 0.5/1 multi-size tree: both kernels reached
  iteration 64 and produced profiles independently certified with
  `verdict=certified`. Median wall time was `0.1772 s` scalar vs `0.1731 s`
  NEON (`1.024x` wall; solve time `0.0941 s` vs `0.0897 s`, `1.049x`); the
  small full-solve gain reflects that traversal and exact best-response work
  dominate this fixture. The strategy hashes differ because F64 reduction order
  differs, while certified NashConv agrees within `1e-6` (`2.56865387956728`
  vs `2.568653879567284` chips; exact values are in the report).

Timings are noisy and are published as evidence, not enforced as a blocking
CI threshold. The blocking checks are the differential and certification
tests above.

## Rebuild checks

```sh
cmake -S . -B build
cmake --build build --target test_pe_compute_simd pe-plo4-lane-a \
  pe-plo4-certify mpf_run_with_metrics bench_pe_compute
ctest --test-dir build -R 'test_pe_compute_simd|pe_plo4_compute_simd_parity' \
  --output-on-failure
```
