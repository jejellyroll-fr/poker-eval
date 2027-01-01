# PLO4 blocker-aware compatible-mass index (issue #633)

## Scope

`plo4_combo_mass()` in the PLO4 river certification path answers, for every
hero combo, the opponent reach mass on combos compatible with that hero.
The previous implementation called `pe_showdown_vector_mass()` once per hero
combo.  That sweep repeated dead-board checks and pairwise blocker tests for
every query, even though the board and both ranges stay fixed for the whole
solve/certification.

Issue #633 profiles that aggregation, implements a cached candidate, and
measures it against the sweep.  The selected candidate is a **cached
subset-key compatible-mass index**.  It changes only the PLO4 certification
compatible-mass path; the scalar showdown callback and the multi-way path are
not changed.

## Candidates compared

| Candidate | Result | Reason |
|---|---|---|
| Cached subset-key mass index | **Selected** | Removes repeated O(width^2) sweeps; 2.7–3.6x solve, 1.6–1.8x BR end-to-end, 64–201x on the isolated query path at 1024–19000 combos. |
| SIMD query batches | Not selected | After the index, the query loop is 15 memory-bound table lookups per hero.  The measured scalar index already leaves a small query phase (4–304 µs); no SIMD complexity is justified before the index is measured. |
| Thread-local accumulation | Not selected | Each certification context owns its index and scratch.  Vector traversal is single-threaded per context and the fixed subset order gives deterministic reduction. |
| Device execution | Deferred | The issue #335 transfer/bandwidth analysis is the gate.  The CPU index removes the repeated sweep first. |

## Implementation

Public primitive: `include/poker_eval/solver/pe_plo4_mass_index.h`,
implementation `src/solver/domain/plo4_mass_index.c`.

- Each range is precomputed once into the 15 non-empty card-subset keys of
  every four-card combo, with a combinadic direct table of **294,203 slots**.
  Dead-board combos are marked blocked and return zero in both directions.
- A query folds the current opponent reach once into the table, tracking
  dirty slots in a touched list.  The next query clears only touched slots, so
  zero support or changed action reach cannot read stale values.
- Each hero query does inclusion-exclusion over its 15 subset lookups, then
  clamps a tiny negative rounding residue with the same
  `1e-9 * (1 + total)` rule as the sweep.
- A hero whose mass is `<= 1e-7 * total` (tiny legal mass or a zero-support
  cancellation) falls back to an exact pairwise loop over active opponents.
  This protects small legal support and zero support.  The production path
  keeps the original sweep below width 32, where that fallback would dominate.
- `plo4_certification.c` builds the index in `build_ranges()` for widths
  `>= 32` (`PE_SHOWDOWN_PLO4_MIN_OPPONENTS`) and uses it in
  `plo4_combo_mass()`.  `--blocker-mass legacy|cached` selects the old sweep
  for comparison; cached is the default.  The legacy sweep remains the
  numeric-order reference and safety path.
- `pe-plo4-mass-bench` exposes the micro-probe JSON schema
  `pe-plo4-blocker-mass-bench/v1` (dense/sparse cases, phases, memory,
  counters, correctness, and a separately labelled `full_range`
  `timing_only` case).

## Correctness gates

The gates pass before any timing is ranked:

- `test_plo4_mass_index` (12,006 checks): differential dense/sparse oracle
  for widths 32..1024 (worst absolute error `6.25e-13`), pairwise oracle,
  zero support, stale reach guard, tiny legal mass, blockers, invalid inputs,
  metrics/phases.
- `pe_plo4_blocker_mass_parity` CTest: validates the probe schema and all
  correctness fields, checks a frozen legacy-solved multi-size profile under
  the cached certifier, and compares paired lane A legacy/cached runs.
- Probe mass budget: `|delta mass| <= 1e-9 * (1 + total)`.  Every dense/sparse
  case is inside budget; largest observed error is `1.82e-11` at 19000 combos.
  The full-range timing-only case is also inside budget (`8.73e-10`).
- Zero support and stale-reach guard are true for all cases.
- Frozen-strategy BR: a 32-combo profile solved with
  `--blocker-mass legacy` is certified by `pe-plo4-certify` (cached default):
  verdict `certified`, converged, NashConv `34.44422278601316` chips,
  absolute difference from lane A `7.11e-15`.
- End-to-end lane A NashConv difference between legacy and cached is at most
  `2.86e-13`; exploitability difference is at most `7.14e-11` mbb/game.

## Isolated aggregation probe

Host: Darwin arm64 (10 logical CPUs), median of 5 repetitions, board
`Ks9h6d3c2h`, deterministic dense and sparse ranges.  Times are per query;
`build` is the one-time index construction.

| Kind | Width | Sweep ms | Index ms | Speedup | Build ms | Reset µs | Accum µs | Query µs | Index B | Scratch B | Resident B | Peak touched slots | Build amortized (queries) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| dense | 1024 | 1.964 | 0.016 | 122.8x | 0.183 | 2 | 11 | 3 | 139,264 | 3,534,532 | 3,674,004 | 5,624 | 0.09 |
| sparse | 1024 | 0.692 | 0.005 | 138.4x | 0.261 | 0 | 2 | 3 | 139,264 | 3,534,532 | 3,674,004 | 1,222 | 0.38 |
| dense | 4096 | 8.796 | 0.110 | 80.0x | 1.005 | 6 | 75 | 29 | 557,056 | 3,546,820 | 4,104,084 | 15,292 | 0.12 |
| sparse | 4096 | 4.029 | 0.020 | 201.4x | 1.031 | 1 | 8 | 12 | 557,056 | 3,546,820 | 4,104,084 | 3,462 | 0.26 |
| dense | 19000 | 27.297 | 0.424 | 64.4x | 4.734 | 22 | 344 | 68 | 2,584,000 | 3,606,436 | 6,190,644 | 36,141 | 0.18 |
| sparse | 19000 | 19.600 | 0.187 | 104.8x | 6.258 | 5 | 68 | 84 | 2,584,000 | 3,606,436 | 6,190,644 | 10,616 | 0.32 |

Phase times are measured on the last query only when metrics are requested.
Scratch is fixed by the 294,203-slot table plus touched/active lists; the index
itself is `2 * 15 * width * 4` bytes for subset keys plus two mask arrays.
The cached query never allocates.

### Full range (separate, timing only)

| Width | Sweep s | Index s | Speedup | Build s | Resident B | Peak touched slots |
|---:|---:|---:|---:|---:|---:|---:|
| 178365 | 0.3706 | 0.00673 | 55.1x | 0.0463 | 28,501,744 | 195,708 |

This row is labelled `timing_only` and is not used as a ranking gate.

### Break-even

The dense query path wins from the smallest probed width 32; both dense and
sparse win from width 64 in the published run, while isolated microsecond
timings at the smallest widths are sensitive to timer resolution and host
noise (sparse width 32 was at the resolution floor here, and another run had
sparse width 128 at the floor).  The index build is under 0.34 ms through
1024 combos and 6.3 ms at 19000, amortized in **under 0.5 queries** at
1024–19000.  Production therefore enables the cached index from width 32 and
keeps the legacy sweep below it.

## End-to-end lane A solve and BR

Separate measurements, same paired command, 20 iterations, board
`Ks9h6d3c2h`, pot 40, stack 160, bet 40, DCFR, seed 11, one thread.  Solve and
BR are reported separately.

| Width | Solve legacy s | Solve cached s | Solve speedup | BR legacy s | BR cached s | BR speedup | NashConv abs diff | Exploitability abs diff (mbb/game) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1024 | 0.5219 | 0.1910 | 2.73x | 0.1213 | 0.0759 | 1.60x | 5.15e-14 | 1.30e-11 |
| 4096 | 1.9116 | 0.5345 | 3.58x | 0.5302 | 0.2959 | 1.79x | 1.23e-13 | 3.07e-11 |
| 19000 | 6.3090 | 2.2114 | 2.85x | 2.0552 | 1.2758 | 1.61x | 2.86e-13 | 7.14e-11 |

Timings are single paired runs on one macOS host and are evidence, not CI
thresholds.  They include solve and exact BR separately so the BR workload is
not hidden inside solve.

## Reproduction

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=ON
cmake --build build --target pe-plo4-mass-bench pe-plo4-lane-a \
    pe-plo4-certify test_plo4_mass_index -j
ctest --test-dir build -R 'test_plo4_mass_index|pe_plo4_blocker_mass_parity' \
    --output-on-failure
python3 benchmarks/solver/plo4_blocker_mass_probe.py \
    --bench build/tools/pe-plo4-mass-bench \
    --solver build/tools/pe-plo4-lane-a \
    --certify build/tools/pe-plo4-certify \
    --repetitions 5 \
    --out docs/cfr/research/plo4_blocker_mass_benchmark.json
```

Published artifact: `docs/cfr/research/plo4_blocker_mass_benchmark.json`
(schema `pe-plo4-blocker-mass-report/v1`).  It contains host metadata,
micro-probe cases, explicit cache counters/table sizes, break-even rows,
separate solve/BR end-to-end rows, frozen-strategy certification and the
candidate decision.

## Limits

- The micro-probe uses deterministic fixed ranges on one board; it does not
  claim a workload-wide win for every range shape.
- The cached index is an internal PLO4 certification primitive, single-threaded
  per index; callers must synchronize concurrent queries.
- The full-range case is published separately and labelled `timing_only`.
- `pe-plo4-certify` tree certification uses the default cached path; the
  frozen profile is generated with the legacy sweep to cross-check numeric
  parity.
- The device execution path remains deferred to the issue #335 bandwidth gate.
