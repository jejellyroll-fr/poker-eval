# Issue #341 — five-spot VAD/WOP evaluation

This is a bounded production-lane evaluation of the experimental VAD-CFR and
WOP-CFR presets, using the five PLO4 HU river fixtures from issue #284. It does
not complete issue #341: independent iteration-level parity and the paper's
full game reproduction are still outstanding.
The presets follow the pinned [paper revision v3](https://arxiv.org/abs/2602.16928v3);
this benchmark evaluates the repository implementation, not the paper's full
18-game reproduction.

## Method

- Apple M5, macOS 27.0.1, CPU F64 `pe-plo4-lane-a`.
- 64 sampled private-hand combos per player, four paired seeds (11, 23, 37,
  47), 1,000 fixed iterations, exact BR every 100 iterations.
- CFR, CFR+, fixed DCFR, HS-DCFR(15), HS-DCFR(30), WOP-CFR and VAD-CFR use the
  same spots, sampled ranges, seeds, iteration horizon and exact BR evaluator.
- BR is exact on each declared 64-combo range sample; the results are not
  full-range PLO4 certificates. The stored JSON records per-seed metrics,
  paired differences, memory, solve time, BR time and environment details.

## Median exploitability at iteration 1,000

Values are mbb/game; lower is better.

| Method | K9 certified | A7 dry | QJ wet | 77 paired | T9 coordinated |
|---|---:|---:|---:|---:|---:|
| CFR | 30.480 | 27.688 | 42.176 | 29.073 | 27.282 |
| CFR+ | 2.351 | 2.006 | 2.964 | 1.918 | 1.843 |
| DCFR | 32.204 | 26.539 | 39.370 | 29.128 | 28.636 |
| HS-DCFR(15) | 26.023 | 20.054 | 30.464 | 23.482 | 19.882 |
| HS-DCFR(30) | 18.777 | 14.285 | 22.268 | 16.867 | 13.509 |
| WOP-CFR | 3.494 | 2.651 | 3.804 | 2.913 | 3.157 |
| VAD-CFR | 45.786 | 70.588 | 54.539 | 67.034 | 145.949 |

On these bounded samples, WOP-CFR is worse than CFR+ at 1,000 iterations on
all five spots, but substantially better than vanilla CFR. VAD-CFR regresses
against CFR+ on all five spots. The four-seed median for VAD-CFR is also higher
than vanilla CFR on each spot. These are descriptive results for this harness and budget,
not general convergence or full-range performance claims.

## Average-policy warm-up boundary

WOP-CFR and VAD-CFR both default to 500 warm-up iterations. Their average
policy is invalid through iteration 500 and first measurable at iteration
501. The time-to-target runner now records both experimental methods as
unavailable below that minimum instead of trying to certify an empty average.

| Horizon | WOP-CFR | VAD-CFR |
|---:|---|---|
| 499 | unavailable: no valid average policy | unavailable: no valid average policy |
| 500 | unavailable: no valid average policy | unavailable: no valid average policy |
| 501 | exact BR available | exact BR available |
| 1,000 | four-seed evaluation above | four-seed evaluation above |

The 499, 500 and 501 campaigns use one seed to exercise the boundary; the
1,000-iteration comparison uses four paired seeds. All commands are
reproducible through `benchmarks/solver/plo4_time_to_target.py` and the JSON
artifacts alongside this report.

## Independent mechanism ablations

The runner exposes separate `no-warmup`, `no-prediction` and `no-discount`
variants for each algorithm. The preset's other mechanisms and constants stay
unchanged. `no-warmup` makes the average policy valid after iteration 1; the
other two keep the 500-iteration default warm-up. Checkpoint hashes include the
selected ablation, so a run cannot resume from a checkpoint created by a
different variant.

The campaign below used the same five 64-combo range samples and four seeds as
the reference campaign, 1,000 fixed iterations, and exact BR at the final
iteration. Values are the median of the five per-spot medians in mbb/game;
the range shows the smallest and largest per-spot medians. Timing, peak RSS,
storage bytes, per-seed outputs and paired confidence intervals are in the JSON
artifact.

| Method | Median | Per-spot range | Median solve ms/iteration | Median peak RSS MiB | Median bytes/infoset |
|---|---:|---:|---:|---:|---:|
| CFR | 29.073 | 27.282–42.176 | 0.2644 | 3.02 | 2,316 |
| WOP-CFR | 3.157 | 2.651–3.804 | 0.2720 | 2.94 | 3,344 |
| WOP-CFR, no warm-up | 4.079 | 3.603–7.142 | 0.2799 | 2.93 | 3,344 |
| WOP-CFR, no prediction | 2.867 | 1.812–4.185 | 0.2857 | 2.94 | 3,344 |
| WOP-CFR, no discount | 31.672 | 22.649–49.321 | 0.2604 | 2.94 | 3,344 |
| VAD-CFR | 67.034 | 45.786–145.949 | 0.2855 | 2.93 | 4,372 |
| VAD-CFR, no warm-up | 72.253 | 54.947–144.017 | 0.2886 | 2.95 | 4,372 |
| VAD-CFR, no prediction | 78.284 | 70.115–85.572 | 0.2878 | 2.94 | 4,372 |
| VAD-CFR, no discount | 15.767 | 11.403–29.224 | 0.2748 | 2.94 | 4,372 |

On these samples, removing WOP prediction modestly improves the median while
removing WOP discounting substantially worsens it. VAD's no-discount variant
improves its median but remains worse than WOP and CFR+ in the earlier report.
Each ablation adds no per-infoset storage beyond its parent algorithm. These
are descriptive results from this CPU F64 harness, not paper parity or a
general convergence claim.

## Artifacts

- `issue341_warmup_499.json`
- `issue341_warmup_500.json`
- `issue341_warmup_501.json`
- `issue341_five_spot_1000.json`
- `issue341_ablations_five_spot_1000.json`

## Remaining work for #341

- Independent iteration-level parity and exhaustive Kuhn/Leduc coverage are
  tracked separately in the solver differential validation work.
- Finish the independent iteration-level parity and exhaustive Kuhn/Leduc
  validation; the PLO4 artifact is not a substitute for those checks.
- Decide separately whether either algorithm merits production support; this
  report makes no such recommendation.
