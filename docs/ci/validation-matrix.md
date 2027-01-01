# Validation matrix

What is verified, and by which job. The base is commit `95ab199a`, with the
examples run inside the install tests. Read it before moving, filtering or
removing a job. Tiers are defined in
[architecture.md](architecture.md).

**R** marks a required check. Short names: *presets* = `Linux GCC`, `Linux
Clang`, `Windows MSVC`, `Windows MinGW` and `macOS Clang (Intel)` in
`cmake.yml`; *native* = `Native Tests` in `ci.yml`; *release* = `Release Build &
Tests`.

"PR" means every pull request unless a path or label condition is named. "Push"
means `push` to `master`.

## Compilers, platforms and build types

| Property | Jobs | PR | Push | Scheduled | Release |
|---|---|---|---|---|---|
| GCC, Release | `Linux GCC` R, release R | yes | yes | weekly (release) | built, not tested |
| Clang, Release | `Linux Clang` R | yes | yes | | |
| MSVC | `Windows MSVC` R | yes | yes | | built, not tested |
| MinGW | `Windows MinGW` R | yes | yes | | |
| AppleClang x86_64 | `macOS Clang (Intel)`, native (Intel) | yes | yes | weekly (native) | built, not tested |
| Apple Silicon | `macos-arm64.yml` | label `macos-arm64` | yes | nightly | built, not tested |
| Linux arm64 | native (ubuntu-24.04-arm) R | yes | yes | weekly | cross-compiled, not tested |
| Windows arm64 | | | | | built, not tested |
| Debug tests | native R (arm), `ASan + UBSan` R | yes | yes | weekly | |
| Release tests with live assertions (`-UNDEBUG`, `/UNDEBUG`) | every Release test build | yes | yes | weekly | |

## Build configurations

| Property | Jobs | Note |
|---|---|---|
| Shared libraries | Linux and macOS presets, `install-test` | |
| Static libraries | `Windows MSVC` R, `install-test-static` | |
| Installed package consumed through `find_package` | the three install jobs | checks shared and static artefacts are what they claim |
| OpenMP on | `Linux GCC`, `Linux Clang`, `Windows MSVC`, `Windows MinGW`, backend parity, `install-test-openmp` | `macOS Clang (Intel)` asks for it but finds none and builds single-threaded |
| OpenMP off | release R, native R, `ASan + UBSan` R, macOS Intel | |
| Portable build (`ENABLE_NATIVE_ARCH=OFF`) | portable job, Linux presets, native, `ASan + UBSan`, arm64 | |
| No ISA flag leaks into global flags | portable job | at `95ab199a` this step could not fail: `rg` was absent from the runner (#746) |
| SIMD runtime dispatch and probing | portable job, every test suite | `validate_7c_random` and `validate_7c_nfs_heavy` are disabled for a known SIMD mismatch |
| `POKER_EVAL_EXPERIMENTAL=ON` | `Experimental API Build & Tests` | only job |
| Sources under `tests/` registered in CMake | `Cross-Module Test Targets` | C sources only |
| C API targets | `Cross-Module Test Targets` | |

## Memory and static analysis

| Property | Jobs | Note |
|---|---|---|
| ASan, UBSan, leak detection over the suite | `ASan + UBSan` R; weekly Debug + Sanitizers and Quarantined Tests | required job excludes `sanitizer-skip`; the weekly quarantine job runs it separately |
| Leak threshold on a CFR solve | Valgrind | at `95ab199a` only leaked bytes were compared, so an invalid read did not fail the job (#748) |
| Static analysis | `cppcheck` | informative only |

## Correctness, parity and reproducibility

| Property | Jobs | PR | Push |
|---|---|---|---|
| Canonical and Omaha invariants | every full suite; run by name in release R and `ASan + UBSan` R | yes | yes |
| Turn fingerprints (`plo4_turn_tail_fingerprint`, wide sweep) | release R (by name), full suites | yes | yes |
| Omaha turn regression (values and time envelope) | `omaha-turn-regression.yml` | paths | **no** |
| Solver benchmark reproducibility | `solver-benchmark-smoke.yml` | paths | **no** |
| Solver oracle mutations | `solver-oracle-mutations.yml` | paths | paths |
| Sequence-form exact reference | `sequence-form.yml` | paths | paths |
| CPU backend parity | backend parity | yes | yes |
| CUDA and OpenCL backend parity | backend parity | **never executed**: no device on hosted runners, reported `NOT COVERED`; the only device execution in CI is Metal on macOS (`test_compute_regret_gpu`) | |
| Compute benchmark against baseline | release R | warning only | warning only |

## GPU, GUI, examples

| Property | Jobs | Note |
|---|---|---|
| OpenCL sources compile | `gpu-build` (Linux, macOS Intel) | compile only |
| CUDA sources compile and link | `cuda-build` | compile and link only |
| GUI builds with SDL2 | `gui-build` (three platforms) | launch smoke on Linux and macOS, `--help` on Windows |
| GUI builds against sdl2-compat | `gui-build` (macOS Intel, upstream disk images); `macos-arm64.yml` (Homebrew) | pull request and push; the Homebrew build on every event except `pull_request` |
| Examples run | `install-test` (`pe_minimal`, `pe_round_smoke_test`), Linux and macOS Intel | the only jobs that run them |

## Python

| Property | Jobs | Note |
|---|---|---|
| Binding tests in the source tree | presets except MinGW (bindings off) | |
| Every other Python test file, normal, `-O` and `-OO` | `Linux GCC` (`scripts/ci/python_tests.py`) | a new file runs or fails the check; exceptions in `.github/ci/python-tests.json` |
| Tests that need built artefacts | `ctest` registrations in the full suites | replayed under `-O` and `-OO` by the `Linux GCC` step |
| Change-impact planner | `licensing-inventory.yml` | not required and its tests do not block (shadow mode) |
| Known broken, not run | none | `tests/test_multiway_equity.py`, `tests/test_range_equity.py` are listed with a reason and named by every run (#751) |
| Installed wheel, Linux and macOS Intel | `release-check.yml` | pull requests and weekly |
| Installed wheel, macOS arm64 | `macos-arm64.yml` | label, push, nightly |
| Installed wheel, Windows | `release.yml` only | **not exercised before a release** |

## Licences, packaging and publication

| Property | Jobs | PR | Release |
|---|---|---|---|
| Licence inventory, SPDX, source archive SBOM | `licensing-inventory.yml` | yes (report) | |
| Notice files in wheels and FreeBSD archive | `release-check.yml` | yes | |
| Research image SBOMs | `research-image-sbom.yml` | paths | |
| SBOM and notices for every published asset | `release.yml` | | yes |
| FreeBSD build | `release-check.yml` | yes (not weekly) | yes |
| Native release archives run their tests | none | | **no** (the Linux x86_64 archive of v1.3.6 shipped without binaries, #747) |

## Pull request coverage for previously slow or isolated tests

The required `Linux GCC` leg builds the experimental API and runs the
following cases explicitly on pull requests. The preflop smoke supplies the
tree read by the solve.

| Tests | Observed seconds | Decision |
|---|---:|---|
| `test_range_equity_unity`, `test_range_equity_comprehensive` | 0.01, 0.02 | Run on required GCC with OpenMP |
| `test_range_equity_mt`, `test_range_equity_seed_determinism` | 0.00, 1.43 | Run on required GCC with OpenMP |
| `test_video_poker_derivation` | 57.50 | Run on required GCC with OpenMP |
| `test_modern_equity`, `test_akq_game`, `test_cfr_chance_nodes` | 0.00, 17.09, 17.71 | Run on required GCC with experimental API |
| `plo4_certify_full_range`, `pe_preflop_tree_flop_resolves_with_mpf` | 24.04, 154.79 | Run on required GCC, including the preflop smoke dependency |
| `pe_metal_cfr_parity`, `test_compute_regret_gpu` | 0.48, 0.07 | Run on the Apple Silicon Metal job on every PR |

The Linux timings come from [GCC](https://github.com/jejellyroll-fr/poker-eval/actions/runs/52721290654/job/163167473878)
and the [experimental build](https://github.com/jejellyroll-fr/poker-eval/actions/runs/52716235553/job/163150463894).
The Metal timings come from the [Intel build](https://github.com/jejellyroll-fr/poker-eval/actions/runs/52721290654/job/163167473507).
These are individual CI observations. The Apple Silicon job checks that both
Metal tests actually ran and fails on a skip. Metal parity runs on every
pull request. The other Apple Silicon jobs remain opt-in with the
`macos-arm64` label.

For the GCC change, a local CTest inventory comparison on macOS with OpenMP
requested and GPU disabled found 576 tests with the experimental API off and
577 with it on, both before and after the workflow change. The only addition
when enabling the API was `test_modern_equity`. The nine `slow` labels were
unchanged. The change does not modify CMake test registrations. Hosted Linux
and Metal execution still require their respective runners.

## Tests without pull request coverage

| Tests | Run by |
|---|---|
| `validate_7c_random`, `validate_7c_nfs_heavy`, the OpenCL device tests | nobody: disabled |
| `pe_monker_preflop_advisor_differential` | nobody: skipped without private files |

## Labels that select tests

| Label | Effect |
|---|---|
| `slow` | excluded on pull requests by `cmake.yml`, release, native and arm64 native |
| `sanitizer-skip` | excluded from the required sanitizer job and the main weekly pass, then run by the weekly quarantine job |

List them from a configured build tree with `ctest -N -L <label>`.
