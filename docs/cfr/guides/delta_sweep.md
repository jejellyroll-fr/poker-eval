# Delta Sweep: fixed-board Omaha reaches

Issue #354, first prototype tranche. `pe_showdown_delta_t` is a solver-domain
operator for one fixed board, ranges, hand strengths, dead-card mask, pot, and
four-, five-, or six-card high-only hands. The caller creates it from one
opponent reach vector, then replaces that vector through
`pe_showdown_delta_update()`.

The initial state and dense rebuilds call `pe_showdown_wide_mass()`. A sparse
update scans the incoming reach once to collect changed opponent indices, then
applies each signed reach difference to every compatible hero hand's cached
gross share and compatible mass. Its work is
`O(opponent_count + hero_count × changed_opponents)`; it does not walk unchanged
opponents for every hero. A configurable changed-combo fraction selects
between that path and a full sweep. The default threshold estimates dense-sweep
sorting and subset work against the reach scan plus sparse pair visits, with a
0.5 safety factor. It is a cost-model heuristic, not a benchmark-derived
crossover. The algorithm holds per-range arrays and a temporary changed-index
list, and reports worst-case resident and transient byte counts.

`pe_showdown_delta_snapshot()` returns gross shares and compatible masses in
the same units as the sweep. Callers that need net utility can subtract their
investment times the returned mass. The reported absolute error bounds include
the wide sweep's documented residual tolerance and an accumulated IEEE-754
roundoff budget for the sparse updates. A full rebuild resets that budget.
Near-zero masses are clamped only when their negative residue fits inside the
reported mass bound; larger negative values fail closed.

The operator does not cache across board, range-membership, payoff, or chance
changes. Recreate it when any of those inputs changes. It is single-threaded,
opt-in, and is not wired into the production CFR traversal. The explicit
`pe_plo4_cert_evaluate_with_delta_sweep()` entry point can exercise it over the
fixed PLO4 river certificate tree. That path always returns
`not_certified` / `delta_approximation`; it is a tracing prototype, not a
certificate.

`test_pe_showdown_delta` is a direct O(H*O) pairwise oracle for 4-, 5-, and
6-card hands. It compares every hero's gross share and compatible mass after
creation, sparse signed updates, a dense rebuild, repeated updates, and a
rejected negative reach. Each observed difference must fit the state-reported
error bound; the fixtures include non-dyadic reaches, ties, dead cards, and
blockers. A thin-mass fixture also performs repeated updates with large reaches
on hands blocked by every hero while the compatible mass stays below `1e-9`.
This verifies small deterministic traces, not a general proof of the bound.
`pe-plo4-certify --delta-sweep --probe-metrics` exposes the fixed-strategy
best-response iteration trace and runtime metrics for this operator.
`benchmarks/solver/plo4_delta_sweep_probe.py` runs paired exact-sweep and
delta-sweep campaigns and records wall time, process RSS, operator
resident/transient bytes, update density, pair visits and the observed
exploitability difference. The ordinary certification JSON stays unchanged
unless `--probe-metrics` is requested. These are best-response reaches, not
CFR+, DCFR or HS30 solver reaches, and the reported quality difference is
observational rather than a certificate. Example:

```sh
python3 benchmarks/solver/plo4_delta_sweep_probe.py \
  --solver build/local/tools/pe-plo4-certify \\
  --combos 512,2000 --repeats 3 --strategy mixed \\
  --output build/plo4-delta-sweep.json
```

The remaining research work is to capture real CFR+ / DCFR / HS30 reaches,
measure the dense crossover across larger ranges, and stress the error budget
with stronger adversarial cancellation before describing the output as
certified.

## Public ABI

Issue #354 adds cumulative update and memory fields to the public
`pe_showdown_delta_metrics_t` and `pe_plo4_cert_delta_metrics_t` snapshots.
Because snapshot calls write these complete structs, the solver shared library
ABI moves to SOVERSION 10. Applications built against the previous metrics
layouts must be rebuilt with the updated headers.

## Best-response reach probe (2026-12-02)

The checked-in smoke campaign uses the mixed fixed strategy, 24 best-response
iterations, and three repeated exact/delta pairs on the K9 river. At 512 combos
the median wall times were 33.0 ms exact and 26.6 ms delta (1.24x); at 2,000
combos they were 107.6 ms and 82.9 ms (1.30x). Both quality differences were
zero at the reported precision. Peak process RSS medians were 7.27 / 7.45 MB
exact / delta at 512 combos and 8.52 / 9.19 MB at 2,000. However, each changed
reach vector changed about 40-48% of opponent combos, while the crossover
thresholds were 4.69% and 1.30%. The intervening calls were unchanged reaches:
no incremental compatible-pair visits occurred. The observed speedup therefore
does not measure sparse-update benefit and is below the provisional 1.5x target.

The operator used 74,176 resident / 577,536 peak transient bytes at 512 combos
and 288,448 / 2,305,152 bytes at 2,000. These are operator allocations, not
whole-process memory. The full paired reports are in
`benchmarks/baseline/pe_plo4_delta_sweep_best_response_smoke.json`.

## CFR solver reach probe (2026-12-02)

`pe_plo4_cert_solve_with_delta_sweep()` now opts the PLO4 river solve into the
same terminal operator. Its separately versioned result type keeps the
existing `pe_plo4_cert_solve_result_t` layout stable. `pe-plo4-certify
--solve-delta-sweep --preset NAME` uses the solver's actual opponent reach at
each terminal callback; pair it with `--solve --preset NAME` for the exact
reference. Supported presets are CFR+, DCFR and HS-PCFR+(30). The JSON reports
the preset, iteration count, process RSS, update density, rebuilds, pair visits,
operator memory and exact post-solve best-response measurement. The JSON labels
the training path (`exact_sweep` or `delta_sweep_experimental`), the exact
post-solve measurement and `certification: not_claimed`. Delta solve outputs
remain experimental and do not claim a residual or Nash certificate.

The reproducible campaign compares all three presets at 64 and 512 combos,
with 16 iterations and three paired repetitions:

```sh
python3 benchmarks/solver/plo4_cfr_delta_sweep_probe.py \
  --solver build/local/tools/pe-plo4-certify \
  --presets cfr+,dcfr,hs-pcfr+-30 --combos 64,512 \
  --repeats 3 --max-iterations 16 \
  --output build/plo4-cfr-delta-sweep.json
```

The corrected campaign's median speedups ranged from 0.98x to 1.00x at 64
combos and 0.99x to 1.02x at 512. The post-solve exploitability differences
were at most `1.4e-12` mbb/game at the printed precision. At 512 combos,
per-player update densities ranged from 49% to 87%, causing dense rebuilds and
zero compatible-pair visits. At 64 combos, densities ranged from 47% to 87%;
some operators visited compatible pairs, but runtime remained effectively
equal to the exact path. These measurements do not show a throughput advantage
on the tested real solver reaches and are far below the provisional 1.5x
target. They do not measure full-solver time-to-target across larger ranges.

The paired reports are checked in at
`benchmarks/baseline/pe_plo4_delta_sweep_real_cfr_smoke.json`. This result is a
negative/crossover datapoint, not grounds to change solver defaults; real
trace coverage, adversarial residual validation, restart semantics and
time-to-target analysis remain open.
