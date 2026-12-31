# Scheduled DCFR on bounded wide PLO rivers

The [wide river benchmark](plo_wide_time_to_quality.md) supplies the frozen
weighted ranges, rank library and independent legal best-response evaluator.
This additional experiment compares fixed DCFR, HS-DCFR(15) and HS-DCFR(30)
on identical games. The earlier wide benchmark remains unchanged.

The schedule matches `pe_dcfr_params_resolve` with horizon 1000.
For progress `p = min(t / 1000, 1)`, alpha is `1 + 3p`, beta is
`-1 - 2p`, and gamma is `15 - 5p` or `30 - 5p`. The control uses
1.5, 0 and 2. Old regrets are discounted according to their sign before
adding the current advantage. Average deltas use `(t / (t + 1))^gamma`,
matching the reference backend's DCFR weighting. This weighting differs
from the earlier wide benchmark's fixed quadratic averaging.

Build the rank library as described in the linked wide benchmark, then run

```sh
python3 -m benchmarks.solver.plo_wide_hs_dcfr \
  --rank-library /path/to/rank-library --output /new/path/report.json
PE_SOLVER_LIBRARY=/path/to/libpoker_solver \
  python3 -m unittest benchmarks.solver.test_plo_wide_hs_dcfr
```

The [recorded report](../../../benchmarks/baseline/plo_wide_hs_dcfr.json.gz)
contains three wall-time repetitions per method on each deterministic case.
Each method runs in its own process for peak RSS. Solve and verification
times are separate. Target fractions refer to NashConv/2 relative to the
initial 10 BB pot. Hits are first observed checkpoints. No hit is recorded
when the fixed horizon ends before a target is observed.

At 512 combos and 1024 iterations, final exploitability ranges across six
cases are 0.00861–0.01078 BB for fixed DCFR, 0.00677–0.00895 for HS15,
and 0.00464–0.00668 for HS30. The 0.1% pot target was observed in four,
six and six cases respectively. At 2,000 combos and 256 iterations none
reached that target. Peak process RSS was at most about 162.1 MiB.
The 10,000, 25,000 and 40,000-combo cases are recorded as refused before
matrix allocation. The conservative matrix construction estimate is
`40 * combos²` bytes against a 512 MiB budget.

These are simultaneous matrix research solves on finite river games.
The results do not establish native solver speed or full-range performance.
HS-PCFR+ and predictive methods remain outside this experiment.

## Extended 2,000-combo target run

The [extended report](../../../benchmarks/baseline/plo_wide_extended_targets.json.gz)
measures PLO5 and PLO6 on `Ks9d4c2hTs` at 2,000 combos per seat.
It uses the same fixed and scheduled methods, with three timing repetitions
and checkpoints at 256, 512, 1,024 and 2,048 iterations. Other boards retain
their earlier 256-iteration evidence.

At the final checkpoint, fixed / HS15 / HS30 exploitability is approximately
0.00491 / 0.00411 / 0.00305 BB for PLO5 and 0.00440 / 0.00334 / 0.00236 BB
for PLO6. All methods reach the 0.05% pot target on both fixtures.
The 0.01% target remains censored. First observed hits are limited to
the sampled checkpoints. The report includes solve and verification
timings, repetitions, peak RSS and fixture hashes.

Reproduce with the rank library built above

```sh
python3 -m benchmarks.solver.plo_wide_extended_targets \
  --rank-library /path/to/rank-library --output /new/path/extended.json \
  --boards Ks9d4c2hTs --widths 5 6 --checkpoints 256 512 1024 2048 --repeats 3
python3 -m unittest benchmarks.solver.test_plo_wide_extended_targets
```

## Remaining boards at 2,000 combos

The [remaining-board report](../../../benchmarks/baseline/plo_wide_extended_remaining_boards.json.gz)
adds `AhQh8c7d2s` and `7c7dJcQs3h` for both PLO5 and PLO6, using the same
checkpoints and three repetitions. At 2,048 iterations, HS30 reaches the
0.05% pot target on all four added cases. Fixed DCFR does so on the two
PLO6 cases and remains censored on both PLO5 cases. The 0.01% target
remains censored for all methods. These are finite-game results.

The host was shared with other workloads during this run. Wall times vary
substantially and should be interpreted with that contention in mind. The
report preserves each repetition and separates solve from verification time.
It uses the same rank-library hash as the earlier extended report.

```sh
python3 -m benchmarks.solver.plo_wide_extended_targets \
  --rank-library /path/to/rank-library --output /new/path/remaining.json \
  --boards AhQh8c7d2s 7c7dJcQs3h --widths 5 6 \
  --checkpoints 256 512 1024 2048 --repeats 3
```
