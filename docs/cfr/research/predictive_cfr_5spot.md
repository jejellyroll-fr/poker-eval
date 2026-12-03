# Predictive CFR+ comparison on five PLO4 river spots

This report records a CPU F64 comparison of the predictive CFR+ family against
CFR+ and the fixed and scheduled DCFR controls on five heads-up PLO4 river
spots. It extends the existing lane-A time-to-target probe for issues #284,
#339 and #340. The presets remain opt-in; this evidence does not justify a
default change.

## Protocol

- Same lane-A executable, exact best-response evaluator, game tree, sampled
  range size, precision and machine for every method.
- Five spots (`k9_certified`, `a7_dry`, `qj_wet`, `77_paired`,
  `t9_coordinated`), 64 sampled combos, seeds 11, 23, 37 and 47.
- Fixed horizon: 1,000 iterations; exact BR measured at iteration 1,000.
- Time-to-target: common exploitability thresholds of 30, 15 and 3 mbb/game,
  with a 1,000-iteration cap and BR checks every 100 iterations. A cell is
  reached only when the exact measured exploitability is at or below the
  threshold. Counts are out of 20 spot/seed runs per method and threshold.
- Paired uncertainty in the fixed-horizon artifact is a two-sided 95% Student-t
  interval over same-seed differences (candidate minus CFR+), four pairs per
  spot. These intervals describe this sampled campaign; they are not a
  population guarantee.

Machine: Apple M5, arm64, macOS 27.0.1, Python 3.15.2. No run was flagged as
stalled. Wall-clock values are machine-specific. The sampled range means the
seed spread is meaningful here; the benchmark diagnostics report neither inert
methods nor inert seeds.

## Fixed horizon: 1,000 iterations

Values are median exploitability (mbb/game) over four paired seeds per spot.

| Spot | CFR+ | PCFR+ | HS-PCFR+15 | HS-PCFR+30 | PDCFR+ |
|---|---:|---:|---:|---:|---:|
| K9 certified | 2.351 | 0.277 | 0.701 | 1.136 | 0.291 |
| A7 dry | 2.006 | 0.214 | 0.463 | 0.668 | 0.281 |
| QJ wet | 2.964 | 0.386 | 1.044 | 1.661 | 0.550 |
| 77 paired | 1.918 | 0.255 | 0.976 | 1.527 | 0.294 |
| T9 coordinated | 1.843 | 0.284 | 0.906 | 1.250 | 0.230 |
| **Median of spot medians** | **2.006** | **0.277** | **0.906** | **1.250** | **0.291** |

Median solve time per iteration across spots was 0.289 ms for CFR+, 0.549 ms
for PCFR+, 0.290 ms for HS-PCFR+15, 0.293 ms for HS-PCFR+30 and 0.530 ms for
PDCFR+. The predictive schedules reduce exploitability at this iteration
horizon on every tested spot. PCFR+ and PDCFR+ cost about 1.8–1.9 times as much
solve time per iteration as CFR+ in this run; HS-PCFR+15/30 were close to CFR+
per-iteration cost.

Against CFR+ using paired seeds, PCFR+, PDCFR+ and HS-PCFR+15 had 95% intervals
below zero on all five spots. HS-PCFR+30 did so on three spots; its intervals
cross zero on 77 paired and T9 coordinated. The complete means, intervals and
per-seed observations are in the JSON artifact.

Predictive variants reported 17,488 solver storage bytes at four infosets,
compared with 9,264 bytes for CFR+. Peak process RSS remained about 3 MiB for
both, so this tiny tree is not a useful proxy for large-tree memory scaling.

## Equal-quality time-to-target

Each value is the number of reached runs out of 20 (five spots × four seeds).
Median seconds among reached runs are in parentheses; unreached runs were
capped at 1,000 iterations and are excluded from that median.

| Method | 30 mbb/game | 15 mbb/game | 3 mbb/game |
|---|---:|---:|---:|
| CFR+ | 20/20 (0.218 s) | 20/20 (0.294 s) | 18/20 (0.586 s) |
| DCFR | 10/20 (0.654 s) | 0/20 | 0/20 |
| HS-DCFR15 | 18/20 (0.645 s) | 1/20 (0.868 s) | 0/20 |
| HS-DCFR30 | 20/20 (0.471 s) | 6/20 (0.452 s) | 0/20 |
| PCFR+ | 20/20 (0.128 s) | 20/20 (0.142 s) | 20/20 (0.362 s) |
| HS-PCFR+15 | 20/20 (0.086 s) | 20/20 (0.152 s) | 20/20 (0.365 s) |
| HS-PCFR+30 | 20/20 (0.079 s) | 20/20 (0.159 s) | 20/20 (0.429 s) |
| PDCFR+ | 20/20 (0.131 s) | 20/20 (0.141 s) | 20/20 (0.415 s) |

All predictive variants reached all three thresholds on all five spots and
seeds. At 3 mbb/game, CFR+ reached 18/20; the DCFR controls did not reach any
run. For the predictive variants, the 3 mbb/game median times were close to
CFR+; this is evidence about time-to-target on these five sampled river spots,
not a blanket claim that every predictive preset is faster in every regime.

## Scaling results at 512, 1,024 and 2,000 combos

The fixed-horizon scale campaign holds the five river spots, methods, three
seeds (11, 23, 37), F64 CPU lane, 160-iteration horizon and exact-BR interval
(10 iterations) constant. Each artifact contains 75 runs. The range is sampled
at the declared size; exact best response certifies the resulting sampled
game, not the full PLO4 range.

Median final exploitability (mbb/game), across the 15 spot/seed runs per method:

| Combos per range | CFR+ | PCFR+ | HS-PCFR+15 | HS-PCFR+30 | PDCFR+ |
|---:|---:|---:|---:|---:|---:|
| 512 | 73.207 | 7.144 | 8.261 | 8.284 | 6.187 |
| 1,024 | 77.465 | 6.799 | 7.140 | 6.748 | 5.123 |
| 2,000 | 81.095 | 6.259 | 6.353 | 5.918 | 4.798 |

PDCFR+ has the lowest median exploitability on each of the five spots at both
1,024 and 2,000 combos. The 512-combo comparison had a closer contest. These
are results from three sampled seeds at one fixed horizon; they do not establish
global algorithm dominance or time-to-target superiority at these larger
ranges.

Median cost across the same runs:

| Method | Solve ms/iteration (512 / 1,024 / 2,000) | Exact BR seconds (512 / 1,024 / 2,000) | Solver bytes (512 / 1,024 / 2,000) |
|---|---:|---:|---:|
| CFR+ | 14.19 / 54.11 / 199.82 | 0.490 / 1.078 / 2.251 | 66,608 / 132,144 / 263,216 |
| PCFR+ | 22.98 / 86.21 / 324.79 | 0.489 / 1.066 / 2.284 | 132,176 / 263,248 / 525,392 |
| HS-PCFR+15 | 13.81 / 51.77 / 194.05 | 0.483 / 1.094 / 2.239 | 132,176 / 263,248 / 525,392 |
| HS-PCFR+30 | 13.85 / 52.91 / 192.34 | 0.487 / 1.106 / 2.188 | 132,176 / 263,248 / 525,392 |
| PDCFR+ | 23.19 / 88.57 / 314.12 | 0.493 / 1.198 / 2.197 | 132,176 / 263,248 / 525,392 |

The predictive policies use about twice the solver-managed bytes of CFR+ at
each size. Solve and certification costs grow substantially with range size;
the benchmark reports those components separately so BR cost is not mistaken
for solver throughput. Peak RSS is included in each artifact and remains
machine-specific. The current scale artifacts also record the successful
full-vector update pass count and storage bytes per infoset for every run.
PCFR+ and PDCFR+ use two alternating player passes per iteration; CFR+ and
HS-PCFR+ use one simultaneous pass. The count is read from the solver's
execution loop, while bytes per infoset is taken from the storage memory
report. The historical 1,024- and 2,000-combo and 64-combo campaign records
were enriched without rerunning; each JSON names the exact derivation in
`derived_metrics_note`. The new 512-combo turn extension records both fields
directly from the solver report.

## Equal-time quality at the 1,000-iteration cap

For each spot and seed, the probe takes the shortest completed wall time among
the compared methods, including solver and exact-BR work. It then uses each
method's last exact-BR checkpoint at or before that shared budget; it does not
interpolate between checkpoints. The table shows the median of the five
per-spot median exploitabilities and the median paired-seed difference from
CFR+ across all 20 spot/seed pairs. Negative differences favor the candidate.
Per-spot values, selected iterations, and two-sided 95% Student-t intervals
are recorded in the JSON artifact.

| Method | Median exploitability (mbb/game) | Median paired difference vs CFR+ |
|---|---:|---:|
| CFR+ | 2.819 | 0.000 |
| DCFR | 33.633 | 30.947 |
| HS-DCFR15 | 26.679 | 24.509 |
| HS-DCFR30 | 18.223 | 15.946 |
| PCFR+ | 1.093 | -1.356 |
| HS-PCFR+15 | 0.997 | -1.590 |
| HS-PCFR+30 | 1.616 | -1.019 |
| PDCFR+ | 1.020 | -1.310 |

At this small 64-combo range and shared budget (median 0.30 seconds per
spot/seed), the predictive methods retain lower median exploitability than
CFR+; this is a bounded sampled-game comparison, not a general speedup claim.

Artifacts: [`512 fixed horizon`](../../../benchmarks/baseline/pe_plo4_predictive_512_fixed.json),
[`1,024 fixed horizon`](../../../benchmarks/baseline/pe_plo4_predictive_1024_fixed.json),
and [`2,000 fixed horizon`](../../../benchmarks/baseline/pe_plo4_predictive_2000_fixed.json).
The 512-combo river-and-turn extension is reported separately in
[`512 river and turn`](../../../benchmarks/baseline/pe_plo4_predictive_512_all_fixed.json)
so the river-only 512/1,024/2,000 scale comparison remains like-for-like.

## Reproduction

Fixed horizon:

```sh
python3 benchmarks/solver/plo4_time_to_target.py \
  --solver build/ci/tools/pe-plo4-lane-a --spot all \
  --methods cfr_plus,dcfr,dcfr_hs15,dcfr_hs30,pcfr_plus,hs_pcfr_plus_15,hs_pcfr_plus_30,pdcfr_plus \
  --baseline-method cfr_plus --iterations 1000 --fixed-horizon \
  --seeds 11,23,37,47 --combos 64 --interval 100 \
  --output docs/cfr/research/plo4_predictive_5spot_1000.json
```

Time-to-target:

```sh
python3 benchmarks/solver/plo4_time_to_target.py \
  --solver build/ci/tools/pe-plo4-lane-a --spot all \
  --methods cfr_plus,dcfr,dcfr_hs15,dcfr_hs30,pcfr_plus,hs_pcfr_plus_15,hs_pcfr_plus_30,pdcfr_plus \
  --baseline-method cfr_plus --iterations 1000 --targets 30,15,3 \
  --seeds 11,23,37,47 --combos 64 --interval 100 \
  --output docs/cfr/research/plo4_predictive_5spot_time_to_target.json
```

Artifacts: [`plo4_predictive_5spot_1000.json`](plo4_predictive_5spot_1000.json)
and [`plo4_predictive_5spot_time_to_target.json`](plo4_predictive_5spot_time_to_target.json).

## Scope and remaining acceptance work

These runs provide five-spot equal-iteration, equal-quality time-to-target,
equal-time quality, wall-clock, exact-certification, memory, and full-vector
pass-count evidence.
The result is deliberately bounded to the declared sampled river trees; exact
best response certifies each sampled game, not the full PLO4 range. Independent
iteration-level trajectory comparisons cover Kuhn, Leduc, and a synthetic
multi-combo infoset, and checkpoint tests compare resumed predictive solves
with uninterrupted runs. These satisfy the CPU F64 predictive-policy and
checkpoint evidence requested by #339. GPU integration remains a separate,
capability-gated follow-up under #239/#335, and no new solver default is
claimed by this research report.
