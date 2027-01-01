# HydraSolver PLO4 river figures: what poker-eval can and cannot compare

Issue #284 (time to a fixed strategy-quality target). This note records
HydraSolver's published heads-up PLO4 river figures, measures poker-eval on the
same three boards, and lists what is still missing before the two can be put on
one scale. **It is not a reproduction of Hydra's benchmark**: only the board,
the pot and the stack match.

- Reference data: [`hydra_plo4_river_reference.json`](hydra_plo4_river_reference.json)
- Board-matched campaign: [`benchmarks/baseline/pe_plo4_hydra_boards_fixed_horizon.json`](../../../benchmarks/baseline/pe_plo4_hydra_boards_fixed_horizon.json)
- Summary: [`benchmarks/baseline/pe_plo4_hydra_boards_comparison.json`](../../../benchmarks/baseline/pe_plo4_hydra_boards_comparison.json)
- Scripts: `benchmarks/solver/plo4_time_to_target.py --spot hydra` and
  `benchmarks/solver/hydra_plo4_comparison.py`

## 1. What Hydra publishes

Source: <https://hydrasolver.com/proofs/pot-limit-omaha/>, retrieved
2026-12-17. HydraSolver 1.2.10 and 1.2.11, measured by the vendor between
2026-11-16 and 2026-11-22. The figures are self-reported; poker-eval has not
re-measured any of them.

Common game: heads-up river, 20 bb pot, 80 bb behind, the big blind acts first.
Bets and raises are half pot or pot, and pot raises continue until all-in: 24
decisions per spot. Button range "top 10%", big-blind range "top 5% to 15%".
The vendor says a separately written checker in another language rebuilt the
river and computed the best counter-strategy, and matched at 1,000 iterations.

| Spot | Board | Hands (BTN / BB) | 100 it | 250 it | 500 it | 1,000 it |
|---|---|---|---|---|---|---|
| A | `Ks9h6d3c2h` | 18,945 / 19,882 | 0.082% | 0.016% | 0.0051% | 0.0017% |
| B | `QhJh8h4s3d` | 18,369 / 16,790 | 0.234% | 0.053% | 0.018% | 0.0065% |
| C | `Ts9s8d7c2h` | 21,100 / 19,593 | 0.186% | 0.042% | 0.013% | 0.0046% |

Exploitability as a share of the 20 bb pot. Converted to mbb per hand
(`% × 20 bb × 1000 / 100`), the 1,000-iteration figures are 0.34, 1.30 and
0.92 mbb/hand. That conversion **assumes** Hydra's share is half the NashConv
per hand, the convention `pe-plo4-certify` and `pe-plo4-lane-a` use; Hydra
does not publish its formula.

**Not published:** the exact weighted ranges, a tree export, solve
wall-clock, hardware, thread count, peak memory for these spots, the
algorithm and its averaging scheme. The solver page's RAM table ("PLO4
heads-up river sim 5 GB") is a per-product estimate, not a measurement of
these spots.

## 2. Two corrections to how these numbers get quoted

1. **poker-eval's "8 s / ~80 MiB" is a certification time, not a solve
   time.** [plo4_river_certification.md](../guides/plo4_river_certification.md#full-river-range)
   measures the exact best response of one *fixed* strategy over the full
   178,365-combo range, on a single-bet tree. It says nothing about how long
   poker-eval takes to *compute* a near-equilibrium strategy, and it must not
   be put next to a solver's solve time.
2. **Exploitability after N iterations is not a cross-solver quality
   comparison.** Hydra's 1,000-iteration figures and poker-eval's figures
   below come from different trees, ranges and algorithms. The only
   cross-solver claim #284 accepts is wall-clock time to the same
   exploitability target on the same declared game, measured by the same
   evaluator.

## 3. Game-equivalence gap

| Dimension | Hydra spot | poker-eval `hydra_*` spot | Matched |
|---|---|---|---|
| Board | published | same cards | yes |
| Pot / stack | 20 bb / 80 bb | 40 / 160 chips at bb = 2 | yes |
| First to act | big blind (OOP) | seat 1; both seats share one sampled range | n/a |
| Betting tree | ½-pot and pot bets, pot raises to all-in, 24 decisions | one pot-sized bet, call or fold, no raise | **no** |
| Ranges | top 10% / top 5–15%, unpublished lists | seeded uniform sample of the legal hands, same list both seats | **no** |
| Range width | 16,790–21,100 hands | 1,024 combos (§4); 19,000 combos (§5.1) | **no** |
| Rake | not published | none | unknown |
| Exploitability formula | not published | NashConv / 2 per hand, exact BR | assumed |
| Evaluator | vendor's separate checker | lane A exact vector BR (`guarantee=nash`) | **no** |
| Hardware / threads | not published | below | **no** |

The board-matched campaign above used the legacy single-size tree.  Issue
#629 now gives `pe-plo4-lane-a` explicit weighted ranges and a versioned
multi-size pot-limit tree (see
[plo4_weighted_tree.md](../guides/plo4_weighted_tree.md)); its 20 bb / 80 bb
half-pot/pot manifest has 24 decision nodes.  Hydra's exact weighted ranges,
tree export and minimum-raise/rounding choices are still unpublished, so
external comparability remains false and this note is not a Hydra
reproduction.

## 4. Board-matched measurements

Campaign: `pe-plo4-lane-a`, fixed horizon of 1,000 iterations, exact BR every
50 iterations, 1,024 sampled combos per range, seeds 11/23/37, f64 storage,
methods DCFR (fixed), HS-DCFR(30), CFR+, PCFR+ and HS-PCFR+(30). Medians
over the three seeds; each seed samples a different range, so the spread is
between-range variation.

```bash
python3 benchmarks/solver/plo4_time_to_target.py \
    --solver build/local/tools/pe-plo4-lane-a --spot hydra \
    --methods dcfr,dcfr_hs30,cfr_plus,pcfr_plus,hs_pcfr_plus_30 \
    --baseline-method dcfr \
    --fixed-horizon --iterations 1000 --interval 50 --combos 1024 \
    --seeds 11,23,37 \
    --output benchmarks/baseline/pe_plo4_hydra_boards_fixed_horizon.json
python3 benchmarks/solver/hydra_plo4_comparison.py \
    benchmarks/baseline/pe_plo4_hydra_boards_fixed_horizon.json \
    --output benchmarks/baseline/pe_plo4_hydra_boards_comparison.json --markdown
```

Machine: Apple M5, 10 logical cores, macOS 27, Release build of the solver
sources at `e2ac55be` (v1.3.6; no `src/`, `include/` or `tools/` change since),
one solver thread per run. 45 runs, no stalled run, no method or seed flagged as inert.

Exploitability as a share of the 20 bb pot (median over seeds), solve seconds
to the pot-share target (median, exact-BR checkpoints every 50 iterations, so
an upper bound at that resolution, best-response time excluded), solve
milliseconds per iteration and peak RSS:

| Board | Method | 100 it (% pot) | 250 it (% pot) | 500 it (% pot) | 1000 it (% pot) | t→0.1% (s) | t→0.01% (s) | t→0.005% (s) | ms/it | RSS MiB |
|---|---|---|---|---|---|---|---|---|---|---|
| Ks9h6d3c2h | cfr_plus | 0.595 | 0.143 | 0.0427 | 0.0126 | 21 | unreached (0/3) | unreached (0/3) | 56.2 | 4.53 |
| Ks9h6d3c2h | dcfr | 1.29 | 0.529 | 0.248 | 0.119 | unreached (0/3) | unreached (0/3) | unreached (0/3) | 55.2 | 4.81 |
| Ks9h6d3c2h | dcfr_hs30 | 1.2 | 0.446 | 0.184 | 0.0823 | 49.2 | unreached (0/3) | unreached (0/3) | 55.8 | 4.83 |
| Ks9h6d3c2h | hs_pcfr_plus_30 | 0.0497 | 0.0123 | 0.00498 | 0.00222 | 5.52 | 16.3 | 27 | 52.6 | 4.67 |
| Ks9h6d3c2h | pcfr_plus | 0.0523 | 0.0125 | 0.00388 | 0.00152 | 9.17 | 26.8 | 41.7 | 90.3 | 4.61 |
| QhJh8h4s3d | cfr_plus | 0.59 | 0.121 | 0.035 | 0.0102 | 15.7 | unreached (1/3) | unreached (0/3) | 49.8 | 4.72 |
| QhJh8h4s3d | dcfr | 1.36 | 0.512 | 0.238 | 0.113 | unreached (0/3) | unreached (0/3) | unreached (0/3) | 51.9 | 4.47 |
| QhJh8h4s3d | dcfr_hs30 | 1.26 | 0.395 | 0.163 | 0.0728 | 42.7 | unreached (0/3) | unreached (0/3) | 53.5 | 4.7 |
| QhJh8h4s3d | hs_pcfr_plus_30 | 0.042 | 0.0101 | 0.00385 | 0.00182 | 5 | 14.8 | 19.6 | 48.4 | 4.83 |
| QhJh8h4s3d | pcfr_plus | 0.0488 | 0.0112 | 0.00379 | 0.00133 | 8.58 | 25.2 | 37.4 | 82.6 | 4.27 |
| Ts9s8d7c2h | cfr_plus | 0.462 | 0.0914 | 0.0274 | 0.00812 | 13.1 | 45.6 | unreached (0/3) | 50.5 | 4.34 |
| Ts9s8d7c2h | dcfr | 1.23 | 0.451 | 0.213 | 0.102 | unreached (1/3) | unreached (0/3) | unreached (0/3) | 49.3 | 4.97 |
| Ts9s8d7c2h | dcfr_hs30 | 1.15 | 0.347 | 0.144 | 0.0647 | 40.1 | unreached (0/3) | unreached (0/3) | 49.8 | 4.3 |
| Ts9s8d7c2h | hs_pcfr_plus_30 | 0.0411 | 0.00905 | 0.00337 | 0.00148 | 5.11 | 12.5 | 20.5 | 49.5 | 5.05 |
| Ts9s8d7c2h | pcfr_plus | 0.0391 | 0.00944 | 0.00308 | 0.00103 | 8.3 | 20.9 | 33.1 | 82.2 | 4.36 |

What the numbers say about poker-eval, on this declared game:

- **Predictive CFR is the method to quote.** PCFR+ and HS-PCFR+(30) reach
  0.0010–0.0022% of the pot after 1,000 iterations on all three boards.
  HS-PCFR+(30) reaches 0.005% of the pot in 19.6–27 s of solve time; PCFR+ is
  slightly more accurate at 1,000 iterations but costs 82–91 ms per iteration
  against 48–55 ms, so it gets there later (33–42 s).
- **Fixed DCFR is the slowest method here**: 0.10–0.12% of the pot after
  1,000 iterations, and it misses 0.1% on most seeds. HS-DCFR(30) improves it
  by 30–40% and CFR+ by about 10×, but neither reaches 0.005%.
- **The game is small.** Each run has 4 information sets (one bet size, no
  raise) over 1,024 combos per seat; storage is 129–257 KiB and peak RSS
  under 5.1 MiB. The full exact best response costs about 1 s per run
  (20 measurements).

What they do **not** say: that poker-eval matches, beats or trails Hydra.
Hydra's spots have 24 decisions and ~19k-hand top-% ranges; these have 4
information sets and 1,024 uniformly sampled combos. The similar order of
magnitude at 1,000 iterations (0.0010–0.0022% here, 0.0017–0.0065% for Hydra)
is a coincidence of two different games, not evidence about either solver.

The ms/it and t→target columns above predate the fix in §5, which cuts the
solve cost per iteration by about 5× at 1,024 combos without changing the
exploitability trajectories; they have not been regenerated.

## 5. Scaling with the range width

Same board A, 20 DCFR iterations, seed 11, one exact BR at the end, one
thread, on the machine above. Release build configured like the §4 one
(`BUILD_GPU`, `ENABLE_OPENMP`, bindings and examples off); the project's
default configuration links more libraries and reads about 4 MiB more peak
RSS. "Before" is the solver as of `39f1a31f`, "after" the fix below:

| Combos per range | Solve ms / iteration, before | Solve ms / iteration, after | BR seconds, after | Peak RSS, before | Peak RSS, after |
|---|---|---|---|---|---|
| 1,024 | 53.2 | 10.3 | 0.050 | 4.8 MiB | 5.1 MiB |
| 2,048 | 209.4 | 18.4 | 0.110 | 6.4 MiB | 5.6 MiB |
| 4,096 | 836.7 | 37.2 | 0.253 | 9.8 MiB | 11.7 MiB |
| 8,192 | not run | 76.5 | 0.495 | not run | 14.1 MiB |
| 19,000 | not run (≈18 s extrapolated) | 169.9 | 1.254 | not run | 40.8 MiB |
| 178,365 (full range, enumerated, 2 iterations) | not run (≈26 min extrapolated) | 1,632 | 11.09 | not run | 187.4 MiB |

Before the fix the regret updates grew with the square of the range width
(×4 per doubling) while the exact best response grew linearly. The quadratic
term was in the vector traversal (`src/solver/domain/traversal_full_vector.c`),
not in the terminals: at every decision node it priced two per-combo
quantities by walking every (combo, opponent combo) pair through the
compatibility callback:

- the non-acting player's action weight, the acting player's compatible
  reach through the action divided by its total compatible reach;
- the acting player's counterfactual opponent reach for the regret update.

Both are the compatible-mass quantity the best response already takes from
the game's `combo_mass` callback, which the PLO4 adapter answers with one
inclusion-exclusion sweep. Heads-up games that provide the callback now use it
in the traversal too (games with more players keep the pairwise walk). The
sweep is exact in real arithmetic and differs from the pairwise sums by
round-off only; rerunning the checked-in campaigns
(`pe_plo4_time_to_target_spots`, `_targets`, `_turn_spots` and
`pe_plo4_hydra_boards_fixed_horizon`) reproduces every run's iteration count,
stopping reason and target outcome. Exploitability stays within 1e-11
relative of the committed values: at most 9.9e-12 over the 900 checkpoints of
the Hydra-board campaign, and at most 7.4e-14 on the final values of the other
three (330 runs).

At a Hydra-sized range (~19,000 combos) one iteration now costs about 0.17 s,
so 1,000 iterations take about three minutes of solve time plus the exact BR
(about 1.3 s per measurement). The full 178,365-combo river costs about 1.6 s
per iteration; that width was timed, not compared against the old path. The range width no longer blocks a matched comparison; the
range input and the tree in §6 still do.

### 5.1 The board campaign at 19,000 combos

The §4 campaign rerun at 19,000 sampled combos per range, Hydra's range width,
with everything else unchanged. Solver at the fix (`cd4a6cfd`), built with the
§5 configuration:

```bash
python3 benchmarks/solver/plo4_time_to_target.py \
    --solver build/lean/tools/pe-plo4-lane-a --spot hydra \
    --methods dcfr,dcfr_hs30,cfr_plus,pcfr_plus,hs_pcfr_plus_30 \
    --baseline-method dcfr \
    --fixed-horizon --iterations 1000 --interval 50 --combos 19000 \
    --seeds 11,23,37 \
    --output benchmarks/baseline/pe_plo4_hydra_boards_19000_fixed_horizon.json
python3 benchmarks/solver/hydra_plo4_comparison.py \
    benchmarks/baseline/pe_plo4_hydra_boards_19000_fixed_horizon.json \
    --output benchmarks/baseline/pe_plo4_hydra_boards_19000_comparison.json --markdown
```

45 runs, all complete at the 1,000-iteration budget, run one after the other
on the machine above. Wall time was about 3 h 25 min. Columns as in §4:

| Board | Method | 100 it (% pot) | 250 it (% pot) | 500 it (% pot) | 1000 it (% pot) | t→0.1% (s) | t→0.01% (s) | t→0.005% (s) | ms/it | RSS MiB |
|---|---|---|---|---|---|---|---|---|---|---|
| Ks9h6d3c2h | cfr_plus | 0.609 | 0.168 | 0.0488 | 0.0142 | 58.8 | unreached (0/3) | unreached (0/3) | 169 | 41.4 |
| Ks9h6d3c2h | dcfr | 1.29 | 0.563 | 0.265 | 0.128 | unreached (0/3) | unreached (0/3) | unreached (0/3) | 187 | 41.5 |
| Ks9h6d3c2h | dcfr_hs30 | 1.2 | 0.479 | 0.204 | 0.0917 | 160 | unreached (0/3) | unreached (0/3) | 171 | 40.8 |
| Ks9h6d3c2h | hs_pcfr_plus_30 | 0.0408 | 0.00829 | 0.00265 | 0.00081 | 19 | 44.7 | 62.8 | 177 | 51.5 |
| Ks9h6d3c2h | pcfr_plus | 0.0475 | 0.0108 | 0.00338 | 0.001 | 29.6 | 87.6 | 133 | 298 | 44.6 |
| QhJh8h4s3d | cfr_plus | 0.588 | 0.118 | 0.034 | 0.00967 | 51.4 | 171 | unreached (0/3) | 171 | 40.3 |
| QhJh8h4s3d | dcfr | 1.37 | 0.518 | 0.238 | 0.112 | unreached (0/3) | unreached (0/3) | unreached (0/3) | 190 | 40.1 |
| QhJh8h4s3d | dcfr_hs30 | 1.27 | 0.407 | 0.166 | 0.0733 | 145 | unreached (0/3) | unreached (0/3) | 182 | 41.5 |
| QhJh8h4s3d | hs_pcfr_plus_30 | 0.0395 | 0.00624 | 0.00171 | 0.0005 | 31.3 | 65.6 | 93.3 | 315 | 52.7 |
| QhJh8h4s3d | pcfr_plus | 0.0448 | 0.00909 | 0.00257 | 0.000681 | 40 | 105 | 159 | 455 | 45.5 |
| Ts9s8d7c2h | cfr_plus | 0.469 | 0.0914 | 0.0267 | 0.00797 | 60.9 | 218 | unreached (0/3) | 241 | 43.8 |
| Ts9s8d7c2h | dcfr | 1.21 | 0.452 | 0.213 | 0.102 | unreached (0/3) | unreached (0/3) | unreached (0/3) | 235 | 47.4 |
| Ts9s8d7c2h | dcfr_hs30 | 1.19 | 0.384 | 0.16 | 0.071 | 155 | unreached (0/3) | unreached (0/3) | 194 | 44.1 |
| Ts9s8d7c2h | hs_pcfr_plus_30 | 0.0421 | 0.00651 | 0.00223 | 0.000653 | 17.7 | 46.1 | 56.1 | 186 | 53 |
| Ts9s8d7c2h | pcfr_plus | 0.0366 | 0.00852 | 0.00294 | 0.000971 | 39.2 | 98.2 | 146 | 352 | 49.3 |

Against the 1,024-combo table in §4:

- **Per iteration, DCFR, HS-DCFR(30) and CFR+ converge about as before.** At
  1,000 iterations they sit within about 15% of their 1,024-combo values on
  every board, some higher and some lower. The wider sample does not make the
  game easier or harder for them.
- **The predictive methods converge further.** PCFR+ and HS-PCFR+(30) reach
  0.0005–0.0010% of the pot at 1,000 iterations, against 0.0010–0.0022% at
  1,024 combos. HS-PCFR+(30) is now ahead of PCFR+ at 1,000 iterations on all
  three boards; at 1,024 combos it was behind. HS-PCFR+(30) reaches 0.005% of
  the pot in 56–93 s of solve time, PCFR+ in 133–159 s.
- **The cost scales with the range width.** Non-predictive methods cost
  169–241 ms per iteration, about 16–23× the 10.3 ms of §5's 1,024-combo
  row, for 18.6× the combos. The predictive methods cost
  177–455 ms. The ms/it spread across boards for one method (DCFR 187–235,
  PCFR+ 298–455) is wider than the workload explains, since the tree and the
  range width are the same on every board. Read these timings as one
  machine's wall clock, not as a ranking. A full run of
  1,000 iterations with 20 exact BRs took 3–8 minutes; one BR took
  1.1–2.0 s.
- **Memory stays small.** Storage is 4.0–8.0 MiB per run; peak RSS is
  39–65 MiB, with medians of 40–53 MiB.

The range width now falls inside Hydra's 16,790–21,100 hands, but the ranges
themselves do not: these are seeded uniform samples of the legal hands, the
same list for both seats, not top-% ranges, and the tree still has 4
information sets against Hydra's 24 decisions. The 1,000-iteration figures
(0.0005–0.0010% here, 0.0017–0.0065% for Hydra) are still not a comparison
of the two solvers.

## 6. What a real comparison needs

In order:

1. **Range input** for lane A and the certifier: weighted per-combo ranges
   (e.g. through the [PLO range syntax](../guides/plo_range_syntax.md)),
   instead of a seeded uniform sample. Issue #629 added explicit weighted
   ranges to lane A and the core game spec, and issue #632 certifies a frozen
   profile on that declared game with
   [exact tree certification](../guides/plo4_tree_certification.md).
2. **A multi-size tree** with raises to all-in in lane A and in the
   certifier, so the 24-decision tree can be declared and certified. Issue
   #629 added the declared tree to lane A and the core game spec; issue #632
   added manifest reconstruction, validation and exact best-response
   certification of frozen profiles on that tree.
3. ~~**A solve that scales like the BR**~~: done (§5). A ~19k-combo river
   now costs about 0.17 s per iteration instead of about 18 s.
4. **Hydra's exact inputs**: weighted range lists, tree export, and, for a
   time comparison, solve time, hardware, threads and peak RSS on the same
   machine.
5. **One evaluator for both**: import Hydra's frozen strategy and certify it
   with `pe-plo4-certify` (see
   [external_strategy_certification.md](../guides/external_strategy_certification.md)),
   so both exploitabilities come from the same best response.

The declared tree and frozen-profile certification path now exist, but Hydra's
exact ranges and tree export are still not published. Poker-eval therefore
still publishes only the board-matched numbers above, labelled as such, until
the external inputs in 4 and 5 are available.

## 7. Draft question for the Hydra community (not sent)

> poker-eval is an open-source library with a heads-up PLO4 river solver,
> an exact best-response certifier and a reproducible time-to-target
> benchmark that records peak memory. I'd like to reproduce your three
> published PLO4 river spots. Are the exact weighted ranges, the betting tree,
> the solve times, the hardware/thread count and the peak memory available?
> And is "share of the pot" half the NashConv per hand? The goal is to compare
> on the same game definition and accuracy target rather than on iteration
> counts.
