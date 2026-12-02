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

These runs provide five-spot equal-iteration and equal-quality time-to-target
evidence. The result is deliberately bounded to the declared small sampled
river trees. The test-only Kuhn oracle now compares PCFR+, HS-PCFR+(15/30),
and PDCFR+ regret, prediction, policy and average trajectories at horizons
1–4. This still does not complete #339/#340: Leduc and synthetic-infoset
comparisons, broader benchmark acceptance, and interrupted/resumed checkpoint
evidence remain required. The issue statuses should stay open until those
criteria are met.
