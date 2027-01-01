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

The matched three-repetition study compares CFR+, fixed DCFR, HS-DCFR-15
and HS-DCFR-30 on the same fixtures and checkpoints. CFR+ reached 0.01% of
the pot at checkpoint 2,048 in all six cases. HS-DCFR-30 reached it at
8,192 in all six. The report includes per-run timings and their summaries.
The tiled operators count actual matrix-vector calls separately for solving
and verification. Only scheduled methods have a schedule horizon.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -m benchmarks.solver.plo_wide_tiled \
  --rank-library /tmp/plo-wide-rank.so \
  --output /tmp/plo-tiled-matched.json --fixtures /tmp/plo-tiled-matched.json.gz \
  --sizes 512 --widths 5 6 --methods cfr+ dcfr hs-dcfr-15 hs-dcfr-30 \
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
