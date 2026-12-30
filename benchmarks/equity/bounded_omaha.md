# Bounded Omaha comparison

Run the installed-wheel comparison on macOS or Linux.

```sh
python benchmarks/equity/compare_bounded_omaha.py \
  --budget 20000 --repeats 3 --profile --source-sha SOURCE_SHA --wheel WHEEL_PATH
```

The benchmark uses a fixed hero, two weighted synthetic ranges, and
10, 100 or 1,000 combos per opponent. It covers PLO4/5/6 high on flop,
turn and river with normal and heavy overlap. Each route runs in a fresh
process. Wall time includes Python conversion and excludes input generation.
RSS includes the interpreter and input data. The concrete baseline uses
grouped Python calls to the generic Omaha evaluator and integer-thousandth
EV. The bounded route samples weighted joint deals natively. Both use the
same accepted-sample target with different random streams.

The checked-in macOS arm64 CPython 3.13 report records 324 trials and
artifact hashes. Median route milliseconds for normal-overlap flop trials
follow.

| Combos per opponent | Hole cards | Concrete | Bounded |
|---:|---:|---:|---:|
| 10 | 4 | 44.2 | 16.6 |
| 100 | 4 | 63.5 | 19.5 |
| 1,000 | 4 | 102.3 | 22.5 |
| 1,000 | 5 | 121.9 | 32.5 |
| 1,000 | 6 | 172.1 | 44.5 |

One heavy-overlap workload with 10 five-card combos had no legal joint
assignment. Both routes exhausted the one-million-attempt limit in all repeats.
The largest observed per-seat difference across completed comparisons was
0.0102. Independent exact-turn tests cover high/low variants and weighted
blockers. These measurements do not establish equal precision for all ranges.

With `--profile`, a separate run records native process CPU seconds for
validation, pocket draws and collision checks, board draws, evaluation and
aggregation. Clock calls add overhead, so these values are excluded from the
wall-time comparison. The profiler measures a single process and can be
affected by other threads. The synthetic concrete baseline does not include
FPDB application overhead.
