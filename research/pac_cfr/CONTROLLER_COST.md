# Standalone precision controller cost

The [recorded probe](controller_cost_macos_arm64.json) measures the production
block planner and commit function without a solver or storage adapter. It
uses three actions, 1, 16 or 128 combos, eight deterministic input banks,
and 30,000 independent first updates per sample. Each update starts from the
same F64 controller state. Five repetitions alternate the order of the
controller and validation-only runs.

The reduced fixture selects fixed16, the float fixture exercises reduced
precision selection, and the tied best actions force F64. On the recorded
machine the float fixture selected F32 on every update for 16 and 128 combos.
At one combo it also selected fixed16 for one of the eight banks. The native
controller state occupied 48 bytes per block on this platform.

The timings include planning, committing and counting the selected tier.
The validation-only baseline scans finite values through volatile reads to
prevent loop elimination. It has different semantics and compiler constraints,
so subtracting it does not isolate a precise incremental cost. The raw samples
and medians describe this microbenchmark only. They do not measure storage
allocation, representation conversion, RSS, end-to-end solver speed, or
fallback frequency on a continuing solve. The independent first updates also
exclude the effects of accumulated error and hysteresis over time.

Run on a POSIX host with a C compiler and Python 3.

```sh
python3 research/pac_cfr/controller_cost.py --iterations 30000 --repeats 5 --output /tmp/controller-cost.json
python3 research/pac_cfr/controller_cost.py --audit /tmp/controller-cost.json
python3 -m unittest research.pac_cfr.test_controller_cost
```

The audit checks source hashes, case coverage, decision totals, expected
fixed16 and tie outcomes, and medians. A source change requires a new
measurement to audit against the current tree. No production defaults change.
