# Issue #341 — five-spot VAD/WOP evaluation

This is a bounded production-lane evaluation of the experimental VAD-CFR and
WOP-CFR presets, using the five PLO4 HU river fixtures from issue #284. It does
not complete issue #341: the requested warm-start, optimism/prediction and
discount ablations are still outstanding.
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

## Artifacts

- `issue341_warmup_499.json`
- `issue341_warmup_500.json`
- `issue341_warmup_501.json`
- `issue341_five_spot_1000.json`

## Remaining work for #341

- Independent iteration-level parity and exhaustive Kuhn/Leduc coverage are
  tracked separately in the solver differential validation work.
- Ablate warm-start, optimistic prediction and discounting independently,
  label each modified method, and report costs and quality regressions.
- Decide separately whether either algorithm merits production support; this
  report makes no such recommendation.
