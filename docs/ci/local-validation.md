# Local validation

Commands that reproduce the pull request checks, from the repository root. Status
of each block:

- **macOS verified**: run on 24 December 2026 on Apple Silicon (macOS 27.0, Apple
  clang 21, CMake 4.4, Ninja 1.13, Python 3.15). CI uses other compiler and image
  versions, and Intel for its macOS build jobs, so a local pass is not a CI pass.
- **Linux, not run**: transcribed from the workflows and never executed for this
  page.

CI mostly uses the Makefile generator; `-G Ninja` here only makes builds faster.
Submodules are needed once, otherwise configure downloads Unity:

```sh
git submodule update --init tests/unity
```

## Tier 0: before a push

Seconds, no build (macOS verified):

```sh
git diff --check origin/master...HEAD
bash scripts/check_test_registration.sh
python3 ci/cmake_source_area_report.py --check
python3 ci/licensing_inventory.py
actionlint -shellcheck=          # when .github/ changed
```

Lint the Python files the branch changes, with `ruff` if installed:

```sh
git diff --name-only --diff-filter=d origin/master...HEAD -- '*.py' | xargs -r ruff check
```

Then the tests of what you changed. One development tree, one target, one test
(macOS verified with `test_rake`):

```sh
cmake -S . -B build/dev -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTS=ON \
  -DBUILD_GPU=OFF -DENABLE_OPENMP=OFF -DENABLE_LTO=OFF
cmake --build build/dev --target <test> --parallel 4
ctest --test-dir build/dev -R '^<test>$' --no-tests=error --output-on-failure
```

`--no-tests=error` matters: without it a pattern that matches nothing succeeds.

To run these automatically, put them in `.git/hooks/pre-push`; the repository
installs no hook.

## macOS Apple Silicon

All blocks in this section are macOS verified, `--parallel 4`. Test counts are
those of that run and grow with the suite.

### Release preset (the `macOS Clang (Intel)` job, on arm64)

524 tests passed with `-LE slow`, about 75 s of test time.

```sh
cmake --preset macos
cmake --build --preset macos --parallel 4
ctest --preset macos --output-on-failure --timeout 60 --parallel 4 -LE slow
```

### Debug suite (the `Native Tests` jobs)

499 tests passed, about 140 s of test time.

```sh
cmake -S . -B build/native -G Ninja -DCMAKE_BUILD_TYPE=Debug -DBUILD_TESTS=ON \
  -DBUILD_EXAMPLES=OFF -DBUILD_BINDINGS=OFF -DBUILD_GPU=OFF \
  -DENABLE_OPENMP=OFF -DENABLE_NATIVE_ARCH=OFF
cmake --build build/native --parallel 4
ctest --test-dir build/native --output-on-failure --timeout 300 --parallel 4 -LE slow
```

Drop `-LE slow` to run what `master` runs. `ctest --test-dir build/native -N -L
slow` lists that group.

### ASan and UBSan

On macOS 27 the Apple clang 17 sanitizer runtime spins in
`__asan::InitializeShadowMemory` and never reaches `main`. The command below uses
Homebrew llvm 22 with the 26.5 SDK. Leak detection stays off on macOS
(`detect_leaks=1` aborts the runtime); Linux covers it.

484 tests passed, about 230 s of test time. All `slow` tests are also labelled
`sanitizer-skip`, so this selects the same tests as CI.

```sh
cmake -S . -B build/asan -G Ninja -DCMAKE_BUILD_TYPE=Debug -DENABLE_SANITIZERS=ON \
  -DBUILD_TESTS=ON -DBUILD_EXAMPLES=OFF -DBUILD_BINDINGS=OFF -DBUILD_GPU=OFF \
  -DENABLE_OPENMP=OFF -DENABLE_NATIVE_ARCH=OFF \
  -DCMAKE_C_COMPILER=/opt/homebrew/opt/llvm@22/bin/clang \
  -DCMAKE_CXX_COMPILER=/opt/homebrew/opt/llvm@22/bin/clang++ \
  -DCMAKE_OSX_SYSROOT=/Library/Developer/CommandLineTools/SDKs/MacOSX26.5.sdk
cmake --build build/asan --parallel 4
ASAN_OPTIONS=halt_on_error=1:detect_leaks=0 \
UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1 \
  ctest --test-dir build/asan --output-on-failure --timeout 300 --parallel 4 \
  -LE sanitizer-skip
```

Run the quarantined tests in the same instrumented build with a longer
timeout. The weekly job also compares the selected names with the JUnit results
and fails if any selected test was skipped or did not run.
The macOS command disables leak detection because that runtime aborts with it
enabled. The Linux weekly workflow retains leak detection.
Reconfigure with `-DPE_WEEKLY_SANITIZER_TIMEOUT=3600` to override the
per-test limits for this label.
The instrumented preflop-to-flop solve receives twice that limit, including
when the cache value is overridden. With 3600 seconds it receives 7200 seconds
because a local ASan/UBSan run exceeded 3600 seconds. The weekly job retains
its overall 360-minute limit.

```sh
ASAN_OPTIONS=halt_on_error=1:detect_leaks=0 \
UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1 \
  ctest --test-dir build/asan --output-on-failure --no-tests=error \
  --timeout 3600 -L sanitizer-skip --output-junit sanitizer-quarantine.xml
```

Prove the instrumentation
works before trusting a clean run: a small use-after-free built with the same
flags must report `AddressSanitizer: heap-use-after-free`. `test_wide_sweep`
stays in the sanitizer lane on purpose: its 2,000-combo cases give the deepest
table probe any test builds under instrumentation.

### Installed packages

Shared:

```sh
P="$PWD/build/install/prefix"
cmake -S . -B build/install/lib -G Ninja -DBUILD_TESTS=OFF -DBUILD_EXAMPLES=OFF \
  -DBUILD_BINDINGS=OFF -DBUILD_GPU=OFF -DENABLE_OPENMP=OFF
cmake --build build/install/lib --parallel 4
cmake --install build/install/lib --prefix "$P"
cmake -S ci/install_check -B build/install/consumer -G Ninja -DCMAKE_PREFIX_PATH="$P"
cmake --build build/install/consumer
DYLD_LIBRARY_PATH="$P/lib" build/install/consumer/install_check
```

Static, in its own directories:

```sh
S="$PWD/build/install-static/prefix"
cmake -S . -B build/install-static/lib -G Ninja -DBUILD_SHARED_LIBS=OFF -DBUILD_TESTS=OFF \
  -DBUILD_EXAMPLES=OFF -DBUILD_BINDINGS=OFF -DBUILD_GPU=OFF -DENABLE_OPENMP=OFF
cmake --build build/install-static/lib --parallel 4
cmake --install build/install-static/lib --prefix "$S"
cmake -S ci/install_check -B build/install-static/consumer -G Ninja -DCMAKE_PREFIX_PATH="$S"
cmake --build build/install-static/consumer
build/install-static/consumer/install_check
```

### Cross-module test targets

5 tests.

```sh
cmake -S . -B build/cross -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTS=ON \
  -DBUILD_EXAMPLES=OFF -DBUILD_BINDINGS=ON -DBUILD_C_API=ON \
  -DBUILD_PYTHON_BINDING=OFF -DBUILD_GPU=OFF -DENABLE_OPENMP=OFF
cmake --build build/cross --parallel 4 --target test_c_api_best_five \
  test_c_api_solver test_c_api_cfr_callbacks test_cfr_parallel test_legacy_vector_adapter
ctest --test-dir build/cross --output-on-failure --no-tests=error \
  -R '^(test_c_api_best_five|test_c_api_solver|test_c_api_cfr_callbacks|test_cfr_parallel|test_legacy_vector_adapter)$'
```

### Portable build and ISA flags

```sh
cmake -S . -B build/portable -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_EXPORT_COMPILE_COMMANDS=ON -DBUILD_TESTS=ON -DBUILD_EXAMPLES=OFF \
  -DBUILD_BINDINGS=OFF -DBUILD_GPU=OFF -DENABLE_OPENMP=OFF -DENABLE_NATIVE_ARCH=OFF
cmake --build build/portable --parallel 4 --target test_simd_operations test_pe_runtime
ctest --test-dir build/portable --output-on-failure --no-tests=error \
  -R '^(test_simd_operations|test_pe_runtime)$'
! grep -E -- '-mavx2|-mavx512f|-march=native' build/portable/compile_commands.json \
  | grep -vE 'eval_7c_simd\.c|ofc_simd\.c'
```

The last command checks nothing on arm64, where no x86 flag is ever added. It is
meaningful on x86_64 only.

### Solver checks

The reproducibility smoke and the Omaha turn gate both passed. The gate's time
budget is calibrated on the hosted Linux pool, so locally only its exact values
mean something.

```sh
cmake -S . -B build/solver -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTS=OFF \
  -DBUILD_EXAMPLES=OFF -DBUILD_BINDINGS=OFF -DBUILD_GPU=OFF -DENABLE_OPENMP=OFF
cmake --build build/solver --parallel 4 --target pe-preflop-solve pe-omaha-turn-bench
python3 benchmarks/solver/run_benchmarks.py --suite smoke \
  --solver build/solver/tools/pe-preflop-solve --output-dir build/solver/bench \
  --iterations 64 --repeat 2 --check-reproducibility --strict
python3 benchmarks/solver/omaha_turn_probe.py \
  --bench build/solver/tools/pe-omaha-turn-bench --output build/solver/turn.json
```

### Python tooling tests

13, 140 and 369 tests.

```sh
python3 -m unittest discover -s scripts/tests -p 'test_*.py'
python3 -m unittest discover -s scripts/benchmarks -p 'test_*.py'
python3 -m unittest discover -s benchmarks/solver -p 'test_*.py'
```

`tests.test_licensing_inventory` also needs `spdx-tools==0.8.5`.

## Linux (not run)

Use a preset for the `Linux GCC` or `Linux Clang` job (`linux-clang` likewise):

```sh
cmake --preset linux-gcc
cmake --build --preset linux-gcc --parallel 4
ctest --preset linux-gcc --output-on-failure --timeout 60 --parallel 4 --no-tests=error -LE slow
```

`Release Build & Tests`:

```sh
cmake -S . -B build/release-check -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTS=ON \
  -DBUILD_EXAMPLES=ON -DBUILD_BINDINGS=OFF -DBUILD_GPU=OFF -DENABLE_OPENMP=OFF
cmake --build build/release-check --parallel "$(nproc)"
ctest --test-dir build/release-check --output-on-failure --parallel 4 --no-tests=error -LE slow
```

`ASan + UBSan (full suite)`, with leak detection:

```sh
CC=clang CXX=clang++ cmake -S . -B build/asan -G Ninja -DCMAKE_BUILD_TYPE=Debug \
  -DENABLE_SANITIZERS=ON -DBUILD_TESTS=ON -DBUILD_EXAMPLES=OFF -DBUILD_BINDINGS=OFF \
  -DBUILD_GPU=OFF -DENABLE_OPENMP=OFF -DENABLE_NATIVE_ARCH=OFF
cmake --build build/asan --parallel 4
ASAN_OPTIONS=halt_on_error=1:detect_leaks=1 \
UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1 \
  ctest --test-dir build/asan --output-on-failure --timeout 300 -LE sanitizer-skip
```

The other blocks of the macOS section apply with `nproc` for the job count,
`LD_LIBRARY_PATH` instead of `DYLD_LIBRARY_PATH`, and no compiler or SDK
override. Valgrind, GUI and OpenCL need `valgrind`, `libsdl2-dev`, and
`opencl-headers ocl-icd-opencl-dev`; see `infra-sanitizers.yml`,
`gui-build.yml` and `gpu-build.yml` for their commands.

## Not reproducible from these commands

| Check | Why |
|---|---|
| Windows MSVC and MinGW | need Windows: `cmake --preset windows-msvc` or `windows-mingw` |
| CUDA | needs the `nvidia/cuda:12.6.3-devel-ubuntu22.04` container of `gpu-cuda-build.yml` |
| FreeBSD | runs in a virtual machine action |
| Wheels | `cibuildwheel` needs Docker on Linux |
| Sequence-form oracle | `research/sequence_form/run.sh` needs a Docker daemon |

`scripts/validate_ci.sh` is older than the workflows and does not use their
options; do not take its result for theirs.
