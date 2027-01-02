# Issue #284 bounded turn certified frontier

The [paired cost summary](issue284_turn_paired_cost_summary_v1.json) compares
native process time and process plus offline oracle time at each method's first
observed target. Censored pairs are excluded from ratios and counted separately.
Each pair uses a fresh solve at its reported horizon. Oracle timings share
caches and therefore do not establish cold end-to-end certification speed.
Reproduce the audited summary with

```sh
python3 research/strategy_generalization/turn_certified_frontier.py \
  --audit --cost-summary \
  --output benchmarks/solver/experiments/issue284_turn_certified_frontier_v1.json.gz
```

The [campaign](issue284_turn_certified_frontier_v1.json.gz) contains 81 fresh
solves across three predeclared boards, three range seeds, CFR/CFR+/DCFR and
100/500/1,000 iteration horizons. Each policy was independently evaluated
over compatible private pairs and all legal rivers. The largest native versus
Python per-seat BR-gap discrepancy was 1.63e-14 chips. Each seat has 64
sampled combinations. The [summary](issue284_turn_certified_frontier_summary_v1.json)
contains target coverage, paired solve-time ratios and resource measurements.

| Target as % of pot | CFR | CFR+ | DCFR |
| --- | ---: | ---: | ---: |
| 0.1% | 8/9 | 9/9 | 9/9 |
| 0.05% | 2/9 | 9/9 | 3/9 |
| 0.01% | 0/9 | 9/9 | 0/9 |

Targets use the first observed horizon, with no interpolation. Ratios compare
native solve seconds for matched board and seed pairs that both reached the
target. Censored pairs have no ratio. Each horizon starts a new solve, so these
are checkpoint-based estimates of time to quality. Native BR time, process
wall time, peak RSS, storage and offline oracle time are reported separately.
The oracle caches rank and equity calculations across runs, so its timings
depend on cache warmth.

The host was an Apple M5 arm64 running macOS with Python 3.11.15. The native
Release build used the system C compiler with tests, examples, bindings, GPU
and OpenMP disabled. The operator recorded source revision
`5236974b5128bb5b2bcf7c7160d06155b7d90d7a`; the campaign records the binary
SHA-256. The native solver sources are unchanged between that revision and
this experiment. Build provenance is operator supplied.

The game has one fixed turn bet and no river betting. Results are exact for the
declared sampled ranges, with uniform legal river chance. They do not establish
full-range or multi-size turn performance. Timing is specific to this host.

## Reproduce

Build `pe-plo4-lane-a` in Release mode and use a new output file.

```sh
python3 research/strategy_generalization/turn_certified_frontier.py \
  --binary build/tools/pe-plo4-lane-a --output /tmp/turn-frontier.json.gz
python3 research/strategy_generalization/turn_certified_frontier.py --audit --summary \
  --output benchmarks/solver/experiments/issue284_turn_certified_frontier_v1.json.gz
```

The audit reconstructs all 81 independent BR results and checks the paired
target summary and range identities. It compares exported combo masks and
weights across matched runs in addition to the native hash labels. It rejects
nonfinite or nonpositive solve, BR, elapsed and process durations, and checks
that native elapsed time agrees with solve plus BR time and fits inside process
wall time. The summary command also reports resource
measurements from the archived native reports.

Target fractions multiply the initial pot in chips. Exploitability is half
the sum of the two unilateral BR gains, in chips, so 0.001 means 0.1% of the
pot under that convention. Resource summaries include the observed range and
spread across seeds. Missing RSS remains unavailable. New campaigns hash the
selected game fields only and publish archives without replacing existing files.
The legacy archive remains bound to its original hash and selected game fields.
The [v2 summary](issue284_turn_certified_frontier_summary_v2.json) adds resource
distributions and stopping reasons. The audit checks native execution settings
against the declared campaign before accepting timing comparisons.
