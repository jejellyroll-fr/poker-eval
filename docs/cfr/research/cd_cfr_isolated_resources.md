# CD-CFR isolated resource measurements

The [isolated campaign](../../../benchmarks/baseline/pe_cd_cfr_plo_isolated_macos_arm64.json.gz)
runs each variant in a fresh process on the five bounded PLO4 river games.
Each worker loads the scheduler, builds the game, runs the experiment and
replays the best frozen policy with the rational response oracle. Peak RSS
includes those operations and the Python runtime. It is not solver-only
memory. Process wall time includes startup and replay, while target times
retain the existing solver experiment's timing convention.

The recorded campaign uses 200 rounds, batches of eight, a checkpoint interval
of 20 and three repetitions. Variant order rotates between repetitions.
The report includes the per-run peak, setup and process time, certificate
cost, checkpoint targets, and censored pairs. The median paired speedups
at 5% and 2% of pot were approximately 0.135 and 0.115. All pairs missed 1%.
The 20% time reduction gate failed. Full traversal and rational local
evidence remain expensive in this implementation.

These are synthetic finite games and heuristic selective updates. The
measurements establish no convergence guarantee or production speedup.

The recorded source hashes refer to revision
`6e6c1d5779e36ab1421c5363ccb1c1508add4746`. Subsequent changes annotate
local subprocess calls for static analysis without changing execution.

Reproduce after building `poker_solver` with a new output path

```bash
python3 -m research.cd_cfr.isolated_resources \
  --library /path/to/libpoker_solver.dylib --output /path/to/new.json.gz
PE_CD_CFR_LIBRARY=/path/to/libpoker_solver.dylib \
  python3 -m unittest research.cd_cfr.test_isolated_resources
```

The replay tool also checks checkpoint ordering, counters, nonnegative gaps,
the final iteration and the first observed target or censoring metadata.
Historical checkpoint policies are not stored, so their gaps cannot be
independently recertified by this check.
