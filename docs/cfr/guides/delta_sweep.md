# Delta Sweep: fixed-board Omaha reaches

## Rational bound audit

`tests/test_delta_sweep_rational.py` compares native snapshots against an
independent pairwise oracle using exact rational representations of the
binary64 inputs. It checks signed sparse changes, dense rebuilds, zero reaches,
ties, blockers and cancellation for four-, five- and six-card hands. The
reported bounds must enclose each observed error without an added tolerance.
Run the CTest `pe_delta_sweep_rational_audit` on Unix after building
`poker_solver`. These finite traces test the bounds and do not establish a
general proof or an exploitability certificate.

## Incremental error accounting

For a fixed hero, write the exact mass and share as sums of `r_j` and
`a_j r_j` over compatible opponents, with `a_j` equal to zero, half the pot,
or the pot. Let `d` be the computed change in one reach, `e_d` its absolute
rounding bound, and `e_a` the bound on computing the share factor. The mass
error increases by at most `e_d` plus the rounding error of adding `d` to the
cached mass. The share error increases by at most
`|a_computed| e_d + e_a (|d| + e_d)` plus the rounding errors of the product
and the final addition. This follows by expanding the difference between the
exact and computed products and applying the triangle inequality. The tie
factor needs its own allowance when halving a very small pot enters the
subnormal range.

The implementation adds these allowances to the previous bounds, rounding
bound arithmetic upward with `nextafter`. The local rounding allowance uses
`DBL_EPSILON (|x| + |y|) / (1 - DBL_EPSILON) + DBL_MIN` for addition or
subtraction, with the corresponding product allowance. This accounting assumes
IEEE-754 binary64, round-to-nearest and gradual underflow, without fast-math
or contraction changing the operations. An unrepresentable bound rejects the
update before committing any state. A rebuild replaces the accumulated budget
with the wide sweep bound derived below. Clamping a negative value to zero cannot increase error against
the nonnegative exact value. No bound on a conditional EV ratio or game-level
exploitability follows without further analysis.

## Rebuild error accounting

Let `n` be the opponent count, `q = 2^k` the number of inclusion-exclusion
terms, and `R` an upward-rounded sum of legal reaches. Each subset sum uses
at most `n` additions and each query combines at most `q` terms. Each exact
subset sum is bounded by `R`. With `u = DBL_EPSILON`, the standard rounding
bound `gamma_m = m*u / (1 - m*u)` for `m = n + q + 4` bounds the accumulated
rounding along a term's path. Summing the absolute contributions gives a
mass allowance of `gamma_m * q * (1 + R)`. The unit floor covers absolute
underflow allowances under the stated binary64 assumptions. The share allowance
is twice the pot times the mass allowance, plus `DBL_MIN`, covering the two
queries, their weighted combination and the final multiplication. Bound
arithmetic is rounded upward and unrepresentable bounds are rejected.

The rational audit also exercises repeated cancellation, forced rebuilds and
fresh-state restarts, subnormal tie factors, and atomic rejection when the
rounding budget overflows. A violation fails the test.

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

Call `pe_showdown_delta_rebuild()` to recompute the current reach through
the wide sweep even when the reach is unchanged. This resets the incremental
error budget and counts as one update and one rebuild. A failed rebuild leaves
the previous state intact. A checkpoint can store the fixed operator inputs
and current reach, then recreate the state through the same sweep. For the
same build and floating-point environment, the rebuilt output matches a fresh
creation. The update counters are not restored by creation. Continuing from
an unreconstructed state can differ by roundoff within the reported bounds.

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

The remaining research work is to collect and replay real CFR+ / DCFR / HS30
reach traces, measure the dense crossover across larger ranges, and stress the
error budget with stronger adversarial cancellation before describing the
output as certified.

`pe-plo4-lane-a --reach-trace PATH` collects those traces from
`pe_plo4_cert_solve_observed()` for a five-card river. Its JSONL metadata line
contains the exact padded masks, strengths, priors, board, preset, DCFR
schedule and horizon, combo count and seed; each terminal line contains that
live CFR iteration's two reach vectors, chance factor, pot, investments and
deterministic showdown-terminal ordinal. CFR+, DCFR and HS30 are selected with
the existing `--algorithm` and `--dcfr-schedule` options. Trace collection is
instrumented and is not suitable for end-to-end timing; replay campaigns must
report their own kernel and solver timings.

`pe_plo4_cert_solve_observed()` exposes an opt-in `on_showdown_reach`
callback for each showdown terminal visited by the live training traversal.
The callback runs before the terminal evaluator and does not change the
game's values. Best-response measurements do not invoke it. It is a trace
source; the callback itself does not run or certify Delta-Sweep. A trace
consumer must copy any vectors it keeps after the callback returns.

`benchmarks/solver/plo4_delta_cfr_trace_probe.py` replays each terminal event
for both heroes through the optimized `pe_showdown_wide_mass()` baseline and
the persistent delta operator. It includes initial operator construction,
reach updates and output materialization, checks every share and compatible
mass against the full sweep and the operator's reported bounds, and records
median time, changed density, rebuild/update counts, operator resident bytes,
peak transient bytes, process peak RSS and maximum observed errors. It starts
each replay with empty operator state; deterministic restart therefore means
rebuilding from the first trace reach, with no persisted delta state. It is a
terminal-kernel comparison, not a full-solver time-to-target measurement.

Reproduce the 512-combo capture and replay from a configured build (use the
matching shared-library suffix on the host):

```sh
build/local/tools/pe-plo4-lane-a --board Ks9d4c2hTs --combos 512 --iterations 20 --exploitability-interval 20 --algorithm 'cfr+' --reach-trace build/cfr-plus.jsonl --output build/cfr-plus.json
build/local/tools/pe-plo4-lane-a --board Ks9d4c2hTs --combos 512 --iterations 20 --exploitability-interval 20 --algorithm dcfr --reach-trace build/dcfr.jsonl --output build/dcfr.json
build/local/tools/pe-plo4-lane-a --board Ks9d4c2hTs --combos 512 --iterations 20 --exploitability-interval 20 --algorithm dcfr --dcfr-schedule hs30 --reach-trace build/hs30.jsonl --output build/hs30.json
python3 benchmarks/solver/plo4_delta_cfr_trace_probe.py --library build/local/src/libpoker_solver.dylib --trace build/cfr-plus.jsonl --trace build/dcfr.jsonl --trace build/hs30.jsonl --repeats 7 --output build/delta-cfr-512.json
```

Repeat with `--combos 2000` and `--combos 10000`; use 20 iterations for 2,000
and five iterations for 10,000. PLO4 at 50,000 combos is infeasible for this
full-sweep operator: the existing 2^20 subset table caps each four-card range
at 32,768 combos. The checked-in replay reports are
`benchmarks/baseline/pe_plo4_delta_sweep_cfr_trace_512.json`,
`benchmarks/baseline/pe_plo4_delta_sweep_cfr_trace_2000.json` and
`benchmarks/baseline/pe_plo4_delta_sweep_cfr_trace_10000.json`.

## Public ABI

Issue #354 adds cumulative update and memory fields to the public
`pe_showdown_delta_metrics_t` and `pe_plo4_cert_delta_metrics_t` snapshots.
Because snapshot calls write these complete structs, the solver shared library
ABI is SOVERSION 11 after adding the optional live terminal-reach observer.
Applications built against earlier solver public-struct layouts must be
rebuilt with the updated headers.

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
## Real CFR trace results (2026-12-02)

On the K9 river (board `Ks9d4c2hTs`, seed 1), seven replay repetitions per
trace did not meet the provisional 1.5x target. Across CFR+, DCFR and HS30,
median delta/full terminal-kernel speedups were 0.918–0.931x at 512 combos
(20 iterations), 0.923–0.926x at 2,000 (20 iterations), and 0.977–0.988x at
10,000 (five iterations). The median changed-combo fractions were 49.6–66.6%;
the 10,000-combo traces were 65.6–66.1%. Most updates took the dense rebuild
path. Delta and full outputs agreed exactly or within 2.2e-11 gross share and
1.2e-13 mass on the 512/2,000 traces; the 10,000 traces rebuilt exactly. All
observed errors stayed inside their reported bounds.

Across the six per-trace operators, resident memory was 222,528 / 865,344 /
4,321,344 bytes and peak transient memory per operator was 577,536 /
2,305,152 / 17,817,216 bytes at 512 / 2,000 / 10,000 combos respectively.
Replay-process peak RSS was 28.1 / 37.5 / 59.6 MB. The data rejects sparse
Delta-Sweep as a throughput win for these real reaches at the measured sizes;
it remains opt-in and no default is changed. The 10,000-combo data is a short
five-iteration run, and the 50,000-combo PLO4 case is not supported by the
current subset-table limit. The earlier best-response smoke results above are
retained as a separate trace source.

This does not close #354: a static-cache comparison, more adversarial
cancellation traces, larger feasible campaigns, and full-solver time-to-target
plus independent best-response checks under #284/#348 remain outstanding.

## Two-board replay with validation outside the timed paths

The v2 trace probe retains separate snapshots for each event and hero, then
checks errors after both timed paths. This also fixes aliasing of the final
operator metrics in the v1 replay. The older v1 timings included Python
cross-path validation on the delta side and are not directly comparable.
V2 alternates which native path runs first, includes one warmup, and records
seven paired timings. Timings include ctypes calls, delta creation, snapshots
and destruction. Input preparation and cross-path validation are excluded.
Peak process RSS includes the Python replay buffers.

The source revision for the native Release build was
`313e2a71604f7ce689590320b138d6d3d1e2851f`. The reports pin the library,
probe and trace hashes. Each trace uses seed 1 and 20 iterations of actual
solver reaches. The four reports cover CFR+, DCFR and HS30 on two boards:
[K9 512](../../../benchmarks/baseline/pe_plo4_delta_cfr_trace_v2_k9_512.json),
[K9 2,000](../../../benchmarks/baseline/pe_plo4_delta_cfr_trace_v2_k9_2000.json),
[QJ 512](../../../benchmarks/baseline/pe_plo4_delta_cfr_trace_v2_second_512.json),
[QJ 2,000](../../../benchmarks/baseline/pe_plo4_delta_cfr_trace_v2_second_2000.json).
Median paired speed ratios ranged from 0.964x to 1.113x. No case reached
1.5x. The second board's changed-combo fractions were 49.1–66.2%.
All observed errors were within the reported bounds. This compares the
terminal interfaces on recorded reaches, and does not establish a solver
time-to-quality gain or certify exploitability.

To regenerate the traces with a Release build, run the following for each
board (`Ks9d4c2hTs` and `QhJd8c6s3d`), width (512 and 2000), and method.

```sh
build/local/tools/pe-plo4-lane-a --board QhJd8c6s3d --combos 512 \
  --iterations 20 --exploitability-interval 20 --algorithm dcfr --dcfr-schedule hs30 \
  --reach-trace build/hs30-512.jsonl --output build/hs30-512.json
python3 benchmarks/solver/plo4_delta_cfr_trace_probe.py \
  --library build/local/src/libpoker_solver.dylib \
  --trace build/cfrplus-512.jsonl --trace build/dcfr-512.jsonl --trace build/hs30-512.jsonl \
  --repeats 7 --warmups 1 --output build/trace-v2.json
```

For CFR+ use `--algorithm cfr+`; for DCFR use `--algorithm dcfr`. Use the
platform's shared-library suffix. The trace files are regenerated rather than
committed. The native source revision and binary hash identify the measured
build; local compiler and build differences can change the binary hash.

## Measured full-solve checkpoints

The target probe warms both paths, then runs fresh exact and delta solves
at each iteration budget. Each target uses the first measured checkpoint
at or below the requested mbb/game. Solve-only speedups exclude measured
best-response work. The report also records best-response time and process
wall time, including startup and game construction. Checkpoint search cost
is excluded. A ratio is reported only when both paths reach the target in
every repetition.

```sh
python3 benchmarks/solver/plo4_delta_time_to_target.py \
  --solver build/local/tools/pe-plo4-certify --combos 512,2000 \
  --checkpoints 8,16,32,64,128 --targets 1000,500,250 --repeats 3 \
  --output build/plo4-delta-time-target.json
```

The report at `benchmarks/baseline/pe_plo4_delta_time_to_target.json`
uses the K9 river, CFR+, DCFR and HS-PCFR+(30), with three paired
repetitions. All targets were reached at both range sizes. Solve-only median
speed ratios ranged from 0.848x to 1.122x, below the provisional 1.5x target.
The exact and delta paths reached the same measured iteration checkpoint
in every case. The report records the Release solver binary hash and platform.
Each checkpoint includes peak RSS, precision, stopping reason, public infoset
count, terminal work and delta telemetry where available. The fixture uses
deterministic enumeration and has no random seed. Timing summaries include
the minimum, maximum and spread across repetitions. Target entries label the
evaluator as the solver's internal BR and set `certified` to false.
The post-solve BR is the solver's exact BR, and is not an independent
implementation of the game. This experiment does not authorize a default
change or establish an independent Nash certificate.

## Conditional terminal intervals

`pe_showdown_delta_conditional_bounds` converts the per-output share and
mass error budgets into conservative intervals for share divided by mass.
The calculation rounds interval endpoints outward and intersects them with
the physical range [0, pot]. When the lower mass bound is nonpositive,
the row is marked undefined and returns [0, pot]. A forced rebuild can
reduce accumulated error, but cannot guarantee a useful interval for
arbitrarily thin mass. These intervals describe terminal conditional EV
under the fixed operator and do not certify game-level exploitability.

## Canonical restart check

At a restart boundary, call `pe_showdown_delta_rebuild` on the running
operator and create the replacement from the same masks, strengths, dead
cards, pot, configuration and current reach. The rational audit compares
the rebuilt outputs and bounds, then applies the same sparse and dense
updates to both instances. It checks every output against the independent
pairwise reference for PLO4, PLO5 and PLO6.

Update and rebuild counters start a new interval on the replacement. An
arbitrary incremental snapshot is not a serialized cache checkpoint and
need not match a canonical rebuild bit for bit. Callers must retain the
immutable operator inputs and current reach to reproduce this boundary.

```sh
python3 tests/test_delta_sweep_rational.py /path/to/libpoker_solver.dylib
```

## Frozen-policy best responses

The fixed-bet river solver can export the completed average policy from
either the exact or experimental delta path with
`pe_plo4_cert_solve_timed_export`. The callback buffers are borrowed for
the duration of the callback. Copy all four information sets before
replaying them through `pe_plo4_cert_evaluate`. A callback failure aborts
the export. Multi-size trees and turn boards are outside this entry point.

```sh
build/local/tools/pe-plo4-certify --solve-delta-sweep --independent-br \
  --probe-metrics --combos 512 --max-iterations 32
python3 benchmarks/solver/plo4_delta_time_to_target.py \
  --solver build/local/tools/pe-plo4-certify --independent-br \
  --combos 512,2000 --checkpoints 8,16,32,64,128 \
  --targets 1000,500,250 --repeats 3 --output build/delta-certified.json
```

The v3 campaign evaluates the frozen policy with the PLO4 certifier's
unrestricted best responses. It rejects nonconverged certificates and
disagreement with the solver's reported exploitability. Best-response time
in the campaign is the separate certifier time; process time includes
export, both measurements and construction. Solve time excludes those
measurements. The certificate covers the declared finite river game and
uses the shared showdown implementation. It does not certify full-range
play or establish a delta throughput improvement.

The v3 schema records frozen profiles across presets, range widths,
checkpoints and repetitions. The current campaign and its timing audit are
described below. The default terminal path remains unchanged.

## Paired wall-time audit

The [wall-time audit](../../../benchmarks/baseline/pe_plo4_delta_wall_time_audit_v2.json)
recomputes the first certified target hit for each repetition from the v3
checkpoint records. It verifies the cached hits and checks agreement with the
solver's BR. Ratios divide exact time by delta time within each pair before
taking the median. Missing hits are censored and cannot pass the gate.

The [v1 campaign](../../../benchmarks/baseline/pe_plo4_delta_time_to_target_certified_v1.json)
contains two impossible solve durations exceeding their process wall times.
It remains available for provenance and is excluded from wall-time analysis.
The v2 campaign was rerun with a process-time consistency check.

Across the 18 preset, width and target combinations on the K9 river, v2 paired
median ratios ranged from 0.938x to 1.059x for solve time, 0.952x to 1.064x
for solve plus independent frozen-policy BR, and 0.954x to 1.036x for process
wall time. Process time also includes construction, export and the solver's
internal BR. All pairs reached their targets, and none passed the 1.5x
process-time threshold. This single-board campaign provides no evidence of
a general convergence improvement. The default remains unchanged.

```sh
python3 benchmarks/solver/audit_delta_wall_time.py \
  benchmarks/baseline/pe_plo4_delta_time_to_target_certified_v2.json \
  --output build/delta-wall-time-audit.json
python3 -m unittest discover -s tests -p test_delta_wall_time_audit.py
```

## Independent bounded frozen-policy audit

For at most 128 combos per range, export the actual frozen policy and cards
from an independently evaluated solve, then check it with the Python Omaha
ranker and rational pairwise best-response oracle.

```sh
build/local/tools/pe-plo4-certify --solve-delta-sweep --independent-br \
  --include-frozen-policy --combos 16 --weighted --max-iterations 16 > /tmp/policy.json
python3 -m benchmarks.solver.audit_delta_frozen_policy /tmp/policy.json
PE_PLO4_CERTIFY=build/local/tools/pe-plo4-certify \
  python3 -m unittest discover -s tests -p test_delta_frozen_policy_audit.py
```

The audit enumerates legal weighted pairs and optimizes each player's
information sets without calling the native showdown or BR implementation.
It compares half the sum of unilateral gains in mbb per game, using the
exported second-action probability and its complement. The tolerance is
1e-6 mbb absolute or 1e-9 relative. This fixed-bet river check does not cover
multi-size trees, turn games or full ranges. Its Python evaluation time is
separate from the existing campaign timings and must be charged separately
when reporting end-to-end certification cost.

For a complete paired checkpoint campaign, add `--pairwise-audit` alongside
`--independent-br` to `plo4_delta_time_to_target.py` and use at most 128 combos.
The v4 report retains the inputs for replay at every checkpoint. Its process
time includes the separately measured Python audit and native process time.
Targets use the pairwise result. Solve-only times exclude both certifications.
