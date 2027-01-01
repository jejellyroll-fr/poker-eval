# Blocked terminal operators for wide PLO river studies

The tiled backend evaluates exact weighted compatibility and showdown values
for the same finite river tree as the dense benchmark. It retains ranks and
range arrays and constructs bounded row blocks for each matrix-vector product.
Memory grows with block rows times range width. Work remains quadratic in
range width. The reported array estimate excludes the interpreter and native
library. Peak RSS is measured in a fresh worker for each case and method.

The array gate and explicit pair-visit budget run before allocating terminal
blocks. The visit estimate covers solve and checkpoint verification, excluding
setup. Refused cases retain their reason. The report records solve and
verification time separately, along with target hits and the complete fixture
archive digest. Target hits are checkpoint observations only.

The recorded frontier covers 512 hands per seat for both widths, three boards,
three DCFR schedules and three timing repetitions. The separate wide trial
covers 25,000 and 40,000 hands on one board for each width with one iteration
and one repetition. At 40,000 hands, measured worker peak RSS was about
402 MB for each width. These trials establish feasibility for those inputs
only. They do not reach a quality target or establish a speed comparison
across providers.

## Intermediate 2,000-combo frontier

The intermediate study measures CFR+ and fixed DCFR on all three boards for
both PLO5 and PLO6. Each case uses three timing repetitions and checkpoints
at 1, 4 and 16 iterations. The archived ranges are the full weighted inputs.
The report records setup, solve and verification time, worker peak RSS, legal
pair counts, and target censoring. These short runs establish measured cost
at this size. They do not establish time to any target.

At iteration 16, exploitability ranged from 0.291 to 0.319 BB for CFR+
and from 0.402 to 0.417 BB for DCFR. Neither method reached 0.1%, 0.05%
or 0.01% of the 10 BB pot. The report retains individual timings and all
checkpoint values. The finite-game BR is exact for the declared ranges.

To reproduce, build the rank adapter as in the
[dense benchmark guide](plo_wide_time_to_quality.md) and use new output paths.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -m benchmarks.solver.plo_wide_tiled \
  --rank-library /tmp/plo-wide-rank.so \
  --output /tmp/plo284-intermediate.json --fixtures /tmp/plo284-intermediate.json.gz \
  --sizes 2000 --widths 5 6 --methods cfr+ dcfr --checkpoints 1 4 16 \
  --repeats 3 --max-pair-visits 1000000000
```

The report and fixture archive are stored in
`benchmarks/solver/experiments/issue284_tiled/poker-284-tiled-intermediate.json`
and the adjacent `.json.gz` file. Hardware and library hashes are recorded in
the report. Timings depend on the host and build.

The separate target study runs fixed DCFR for 8,192 iterations on three
boards per width at 512 hands, with three timing repetitions. All six cases
observed the 0.1% and 0.05% pot targets by the 8,192 checkpoint. None
observed the 0.01% target. The reported first crossing is a checkpoint
observation, not an interpolated crossing time. The repetitions use identical
deterministic fixtures.

The schedule target study reuses the target study's exact weighted fixture
archive and compares fixed DCFR, HS-DCFR-15 and HS-DCFR-30 at the same
checkpoints through 8,192 iterations. Fixed DCFR observed the 0.01% pot target
in none of the six cases, HS-DCFR-15 in five, and HS-DCFR-30 in all six.
Both schedules observed the 0.05% target by 2,048 iterations in every case.
This study has one timing repetition per case and method, so timing differences
remain exploratory. The report records checkpoint observations and does not
establish the exact first crossing between checkpoints.

To reproduce the schedule study, use new output paths and the rank adapter
described below.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -m benchmarks.solver.plo_wide_tiled \
  --rank-library /tmp/plo-wide-rank.so \
  --output /tmp/plo-tiled-schedule.json --fixtures /tmp/plo-tiled-schedule.json.gz \
  --sizes 512 --widths 5 6 --methods dcfr hs-dcfr-15 hs-dcfr-30 \
  --checkpoints 8 32 128 512 2048 8192 --repeats 1 --max-pair-visits 30000000000
```

The tiled backend also supports CFR+ through the same simultaneous traversal
and exact quality evaluator as the dense control. Use `--methods cfr+` alone
or alongside the DCFR schedules. Compare only identical fixture digests,
checkpoints and game settings. CFR+ uses regret clipping and linear average
weights. The dense and tiled implementations are checked on small games.

The CFR+ target study reached 0.01% of the pot at the 2,048 checkpoint in
all six 512-combo cases. The fixture digest and checkpoints match the
schedule study. The reports were collected separately. CFR+ timings use three repetitions
per case and report the median and spread. Terminal products are counted at
the operator boundary.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -m benchmarks.solver.plo_wide_tiled \
  --rank-library /tmp/plo-wide-rank.so \
  --output /tmp/plo-tiled-cfr-plus.json --fixtures /tmp/plo-tiled-cfr-plus.json.gz \
  --sizes 512 --widths 5 6 --methods cfr+ \
  --checkpoints 8 32 128 512 2048 8192 --repeats 3 --max-pair-visits 30000000000
```

Build the rank adapter as described in
[the dense benchmark guide](plo_wide_time_to_quality.md), then run from the
repository root. Both output paths must be new.

```sh
python3 -m unittest benchmarks.solver.test_plo_wide_tiled
python3 -m benchmarks.solver.plo_wide_tiled \
  --rank-library /tmp/plo-wide-rank.so \
  --output /tmp/plo-tiled-wide.json --fixtures /tmp/plo-tiled-wide.json.gz \
  --sizes 25000 40000 --widths 5 --boards Ks9d4c2hTs \
  --methods dcfr --checkpoints 1 --repeats 1 --max-pair-visits 40000000000
```

Set `PLO_WIDE_RANK_LIBRARY` when running the tests to check native ranks
against the dense backend. The recorded reports and complete weighted ranges
are under `benchmarks/solver/experiments/issue284_tiled`. Reports contain
machine-specific timings. Larger horizons require an explicit increase to
the work budget.

## Predictive schedules

The tiled runner also supports PCFR+, HS-PCFR+(15/30) and PDCFR+ on
the same finite river game. The prediction is the previous iteration's
negative utility advantage. Predictive regret matching adds the previous
policy's expected loss and subtracts each action's predicted loss before
normalizing positive values. PDCFR+ discounts stored regrets by
`(t-1)^2.3 / ((t-1)^2.3 + 1)` before prediction and update. The
first iteration has discount zero. PCFR+ uses gamma 2, the scheduled
variants use `start - 5 min(t / 1000, 1)`, and PDCFR+ uses gamma 5.
The running average multiplies its previous mass by `(t/(t+1))^gamma`
for PCFR+ and `((t-1)/t)^gamma` for PDCFR+, then adds the current
own-reach-weighted policy. These conventions follow the native CPU
reference update. The benchmark uses its own simultaneous traversal.

Run a bounded comparison with fresh output paths and the rank adapter
built as described in the dense benchmark guide.

```sh
python3 -m unittest benchmarks.solver.test_plo_wide_predictive
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -m benchmarks.solver.plo_wide_tiled \
  --rank-library /tmp/plo-wide-rank.so \
  --output /tmp/plo-predictive.json --fixtures /tmp/plo-predictive.json.gz \
  --sizes 512 --widths 5 6 --methods pcfr+ hs-pcfr+-15 hs-pcfr+-30 pdcfr+ \
  --checkpoints 8 32 128 512 --repeats 3 --max-pair-visits 30000000000
```

The example is a short exploratory horizon. A missing target remains
censored. Three repetitions report the observed timing range and median.
Use identical fixture digests and checkpoints when comparing methods.

The recorded six-case campaign uses the same fixture digest as the CFR+
study. At 512 iterations PCFR+ and PDCFR+ each observed the 0.01% pot target
in six cases. HS-PCFR+(15) and HS-PCFR+(30) each reached it in five cases.
Both scheduled methods missed the paired-board PLO5 case. These are
checkpoint observations across three timing repetitions. The longer CFR+ and
DCFR campaigns have different horizons, so compare only common checkpoints.
The report is in
`benchmarks/solver/experiments/issue284_tiled/poker-284-tiled-predictive.json`.
