# Issue #341 — five-spot VAD/WOP evaluation

This is a bounded evaluation of the experimental VAD-CFR and WOP-CFR presets,
using the five PLO4 HU river fixtures from issue #284. It covers the paper's
two training games and the held-out 4-player Kuhn game with the available paper
CFR baselines. The held-out 3-player Leduc fixture is validated against
OpenSpiel counts and a playthrough; its full 1,000-iteration curve sweep is not
run under the current CPU budget, and that limit is recorded below.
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

## Independent recurrence and exhaustive games

Scalar test references independently derive four consecutive WOP-CFR and
VAD-CFR updates from synthetic regret and average-strategy deltas. They compare
stored regrets, projected policy, accumulated average policy, and VAD EWMA
state against the CPU reference compute adapter. Checkpoint round-trip and
resume continuity remain covered by `test_pe_checkpoint_v2`.

The game-theory integration fixture then runs both default presets for 1,000
deterministic CPU F64 iterations with their 500-iteration warm-start. Its
separate recursive enumerator walks all 30 Kuhn terminal histories and all
5,520 Leduc terminal histories, and independently evaluates the returned
average policy. The Leduc fixture follows OpenSpiel rules (fold, raises of 2
and 4, at most two raises per round; 936 infosets and 5,520 terminal
histories) and replaces the earlier simplified 3,000-terminal fixture. The
exact best-response evaluator measures NashConv; these values are one
deterministic endpoint and are retained as an integration check, not as the
paper's full curves or a convergence guarantee.

| Game | Method | Policy value, player 0 | Exact NashConv |
|---|---|---:|---:|
| Kuhn | WOP-CFR | -0.05517591 | 0.01549424 |
| Kuhn | VAD-CFR | -0.05548762 | 0.00998801 |
| Leduc | WOP-CFR | -0.08560318 | 0.02475959 |
| Leduc | VAD-CFR | -0.08704674 | 0.03941040 |

Full values and enumeration counts are recorded in
`issue341_kuhn_leduc_1000.json`.

Exhaustive tree-shape checks also verify 3-player Kuhn (48 infosets, 312
terminal histories), 4-player Kuhn (160 infosets, 3,960 terminal histories),
2-player Leduc (936 infosets, 5,520 terminal histories) and 3-player Leduc
(25,800 infosets, 1,043,952 terminal histories).

## Paper training-game learning curves

The deterministic curve runner now uses the paper's training-set poker games:
3-player Kuhn and 2-player Leduc. Every point is a fresh CPU F64 solve from the
default zero-regret state (uniform initial policy), with exact exhaustive
policy evaluation and exact unilateral best responses. The horizon is 1,000;
the recorded points include the 500/501 warm-up boundary and later progress.
Reported `exploitability` follows the paper's definition, raw NashConv divided
by player count. Points at iterations 1 and 500 explicitly carry
`average_valid=false` and no exploitability value. The source-versioned data,
per-player policy values, raw NashConv, terminal counts, and all later curve
points are in `issue341_paper_training_curves.json`.

These are reproducible curves for the two poker training games with the WOP
and VAD presets only. The paper's held-out games and CFR baselines are reported
in the next section. In this run, VAD has lower exploitability than WOP at
1,000 iterations on 3-player Kuhn, while WOP has lower exploitability on
2-player Leduc (0.01237979 vs 0.01970520). These small-game endpoints do not
establish which method is preferable for PLO.

## Held-out 4-player Kuhn curves and CFR baselines

The held-out matrix uses the paper's 4-player Kuhn test game: 160 infosets,
3,960 terminal histories, uniform initial state, 1,000 iterations, exact
exhaustive best responses and Expl = raw NashConv / 4. The repository presets
available for multiway games (CFR, CFR+, LCFR and DCFR) are compared with
WOP-CFR and VAD-CFR at iterations 1, 250, 500, 501, 750 and 1,000. Every point
is a fresh solve from zero regret. WOP-CFR and VAD-CFR average policies are
invalid through iteration 500 and first valid at iteration 501.

| Algorithm | Expl at 501 | Expl at 750 | Expl at 1,000 |
|---|---:|---:|---:|
| CFR | 0.007483643 | 0.004907209 | 0.004104865 |
| CFR+ | 0.001256845 | 0.000737242 | 0.000454413 |
| LCFR | 0.005683833 | 0.005282820 | 0.004408496 |
| DCFR | 0.007271683 | 0.004621585 | 0.003445217 |
| WOP-CFR | 0.021484634 | 0.000655396 | 0.000511482 |
| VAD-CFR | 0.061429993 | 0.001682259 | 0.001097208 |

At iteration 1,000, CFR+ has the lowest exploitability, followed by WOP-CFR,
VAD-CFR, DCFR, CFR and LCFR. All six methods converge on this small game; this
ordering is descriptive for this fixture and does not change the PLO
production decision. PCFR+ and HS-PCFR+(30) are unavailable for the held-out
multiway games because the solver rejects predictive presets when
`player_count != 2`. DPCFR+ is not implemented in this repository (follow-up
#342), and PDCFR+ is not substituted for it. Complete points and per-player
values are in `issue341_heldout_curves.json`.

## Held-out 3-player Leduc validation and resource limit

The exact OpenSpiel-compatible 3-player Leduc tree is implemented without
suit-isomorphic reduction: 8 cards (4 ranks x 2 suits), ante 1, raises of 2 in
round 1 and 4 in round 2, at most two raises per round, fold/call/raise, pair
beats high card and ties split. The fixture reproduces 336 private deals,
25,800 infosets and 1,043,952 terminal histories, matching the paper's 25,800
information states. A staged OpenSpiel playthrough with deal [4, 2, 3], public
card 1, round 1 [call, raise, call, fold] and round 2 [raise, call] returns
[-1, 0.5, 0.5]. One-iteration solves succeed for CFR, CFR+, LCFR, DCFR, WOP-CFR
and VAD-CFR; WOP-CFR and VAD-CFR correctly keep `average_valid=false` through
warm-up. PCFR+ and HS-PCFR+(30) are rejected explicitly for this three-player
game.

The full 1,000-iteration 3-player Leduc curve sweep is not run. On the
development Apple M5, one single-thread CFR+ iteration measured 0.586 s and
five iterations 2.919 s, so one 1,000-iteration solve costs roughly 10 minutes
before best-response evaluation. One exact exploitability probe did not
complete within 180 s. Running six algorithms with exact best-response
checkpoints is therefore beyond the repository's CI and interactive budget.
This is recorded as a measured limitation; no suit-isomorphic or reduced-game
result is presented as 3-player Leduc parity.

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
- `issue341_paper_training_curves.json`
- `issue341_heldout_curves.json`

## Remaining work for #341

- No acceptance item remains open. Full 3-player Leduc learning curves remain
  unmeasured under the current CPU budget and are recorded as an explicit
  follow-up limitation in `issue341_heldout_curves.json`.
- The production-support decision is recorded below; keep it separate from
  empirical reproduction and revisit only if broader evidence changes it.

## Production-support decision

Keep both algorithms experimental and opt-in; promote neither to a production
default. WOP-CFR improves substantially over vanilla CFR on the five bounded
PLO4 samples, but loses to CFR+ on every spot and uses more per-infoset memory.
VAD-CFR regresses against CFR+ on every spot and against vanilla CFR on the
four-seed median. The tiny poker training-game curves and the held-out 4-player
Kuhn ordering do not overturn those PLO findings; both VAD-CFR and WOP-CFR
remain experimental and opt-in. This decision is empirical and limited to the
tested games, implementation, and budgets; the full 3-player Leduc curves
remain unmeasured. It is not a convergence or multiway-game claim.
