# Weighted multiway profiling

Run with an installed wheel on macOS or Linux. The benchmark uses three
players, a fixed hero and two explicit weighted synthetic PLO4 ranges.
It reserves the complete board during range generation to keep the same
hands across flop, turn and river cases. Normal and heavy overlap are
separate workloads. The impossible case is available for rejection testing.

```sh
python benchmarks/equity/profile_weighted_multiway.py \
  --sizes 10 100 1000 --streets flop turn river --overlaps normal heavy \
  --repeats 3 --budget 20000 --source-sha SOURCE_SHA --wheel WHEEL_PATH
```

Each route and repeat runs in a fresh process. Peak RSS includes the
interpreter, input generation and library. Repeats use the same seed to
measure runtime variability. The concrete route samples legal joint pockets
by weighted rejection, groups identical matchups, calls the installed
concrete evaluator and aggregates its integer-thousandth EV. This is a
synthetic FPDB-style baseline. The separate FPDB trial is documented in #799.

The native route measures Python range expansion and the native range call
separately. Native validation, collision handling, board sampling and
evaluation remain inside the latter timing. Its board-sample estimate uses
the existing per-matchup budget rule. Complete boards use exhaustive
evaluation. Weighted high counts include range
weights and are not counts of independent samples. The native route is
skipped above `--native-max-product` (default 10,000). Increasing that limit
can cause a large traversal and can exceed the requested sample budget because
the current implementation samples at least once per legal matchup.

## Observations

The checked-in report covers 108 trials on macOS arm64, CPython 3.13.13.
The source and artifact hashes are recorded in the JSON. Median milliseconds
for the normal-overlap flop are shown below.

| Combos per opponent | Joint sampling | Concrete calls | Native expansion | Native range call |
|---:|---:|---:|---:|---:|
| 10 | 38.15 | 14.32 | 0.11 | 10.82 |
| 100 | 48.06 | 28.03 | 0.52 | 14.11 |
| 1,000 | 48.07 | 53.87 | skipped | skipped |

The 1,000-combo case has a Cartesian upper bound of one million.
The native route is deliberately skipped at that size. The concrete route
made 19,598 calls for 20,000 accepted samples in the recorded trial.
The two routes use different sampling allocation schemes, so these timings
do not establish equal precision. Native internal stage timings and PLO5/6
measurements remain to be collected.
