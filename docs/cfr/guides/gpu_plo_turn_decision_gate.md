# GPU decision gate for the PLO turn terminal

Issue #285, phase C; decision frame for #335. This document selects and prices
a possible GPU experiment. It does not add a kernel, change the turn terminal,
or change the solver's CPU default.

## Capability audit

| Existing path | Device work today | Boundary and limitation for the turn gate |
|---|---|---|
| Batched hand evaluator (`src/gpu/eval_batched_*`) | CUDA and OpenCL batch evaluators cover Hold'em and Omaha high hands, including PLO4, PLO5 and PLO6. The Omaha kernels choose exactly two hole cards and three board cards. There are also separate Hi/Lo and other-game entry points. | These APIs accept batches of hands and return hand ranks. The CUDA path packs and copies the input batch to the device and copies ranks back. They do not execute the river filter, blocker-aware pair walk, payoff accumulation or turn reduction. An evaluator-only port targets only the linear pre-compute portion below. |
| Legacy GPU-CFR (`src/gpu/gpu_cfr*`) | CUDA/OpenCL kernels cover regret matching, regret updates, average-strategy accumulation, normalization and CSR SpMV. | `gpu_cfr_adapter.c` performs game traversal and sampled regret-delta calculation on the CPU, then uploads deltas. This is a separate legacy CFR path; it does not put the PLO turn terminal's deal walk on device. |
| Solver v3 GPU evaluator adapter (`src/solver/adapters/evaluator_gpu.c`) | The adapter is present as a selection boundary. | It currently reports zero capabilities, fails creation and returns `PE_EVALUATOR_ERR_UNSUPPORTED`. The batched evaluator is not integrated into this solver port. |
| PLO turn terminal (`src/solver/domain/omaha_river.c`, `include/poker_eval/solver/pe_omaha_turn.h`) | CPU implementation; exact chance expansion and terminal value calculation. | Design A hoists each combo's strength into a per-river table, then the CPU walks compatible opponent pairs. No device kernel performs this walk. |

The audit therefore finds that Omaha evaluation on device exists, but an
Omaha *turn terminal* on device does not. The latter is the relevant gap: the
terminal spends most of its time walking pairs, not evaluating a hand for each
pair.

## Rebased CPU baseline

Use the post-design-A, high-only, heads-up workload on board `AsKd7c2h`, with
48 rivers and the fixed deterministic ranges from
[`plo_turn_pair_walk.md`](plo_turn_pair_walk.md#measured-design-a-before-and-after).
Use the benchmark seed `20261126` (the per-player stream is derived from this
seed and the player index), pot `63`, two players, and three repetitions. The
published measurements are from a 10-core Apple M5 under load 2.9–4.1;
the issue's summary rounds that to load 3.5–4.5. Keep the same host, build,
range data, terminal mode and run protocol for any comparison.

| Case | CPU terminal | Pair visits | Per-visit walk probe | Value fingerprint |
|---|---:|---:|---:|---|
| PLO6, 2,000 combos per player | 1.112–1.121 s (about 1.13 s) | 50,849,064 | 1.03 s walk; 20.2 ns/visit | `ac3016522c620075` |
| PLO6, 2,091 combos per player | 1.213–1.227 s (about 1.21 s) | 55,589,004 | 1.11 s walk; 20.0 ns/visit | `35f87d20638e3909` |
| PLO5, 1,994 combos per player | 1.346–1.363 s | 70,218,300 | 1.30 s walk; 18.5 ns/visit | `89808ba1d1d56085` |

The main gate case is PLO6 at 2,000 combos. The 2,091-combo PLO6 case checks
that the result is not a single-size effect; PLO5 at 1,994 checks the wider
Omaha evaluator path. All cases are heads-up, high-only, use the same fixed
board, seed, ranges and payoffs on CPU and candidate device paths. The
fingerprints pin the deterministic CPU terminal output; they do not measure
strategy quality.

There is already a CPU parallel-river control in the benchmark. It fans the
48 independent river calls over `--threads` lanes and reduces results in
river order, preserving the serial fingerprint. On PLO6/2,091 the published
10-core result is 1.262 s serial versus 0.227 s at eight lanes (5.36×). This
fan-out is currently benchmark-side rather than a solver terminal API, but it
shows that a 2× improvement over serial is not by itself a reason to choose a
GPU. Any prototype comparison must include this CPU control; the PLO6/2,000
eight-lane result still needs a same-seed, same-session measurement.

**Oracle readiness:** issue #283 certifies heads-up PLO4 river strategies. The
PLO6 cases above are terminal benchmarks, not certified betting-tree solves,
and their fingerprints are not a PLO6 best-response oracle. Therefore the
PLO6 strategy-quality gate below is defined but cannot pass until an
independent exact CPU best response covers the selected PLO6 game and exported
strategy. A fast terminal result alone is not a go decision.

## Workload and memory model

`pe_omaha_combo_t` stores a `mask_t` card mask and a `double` reach weight; on
the supported 64-bit build this is 16 bytes per combo. At 2,000 combos that is
32 kB per range, and at 2,091 it is 33.5 kB. For each river the terminal
filters the opponent range, computes one `int64_t` strength per retained
combo, then visits compatible hero/opponent pairs. The inner opponent scan is
in increasing combo order. Each visit uses blocker masks, the opponent's
strength and reach, and payoff/accumulation arithmetic; the hero-side values
are reused for that outer-loop hero. This is a compact, mostly sequential
working set, not a random lookup into a large game tree.

No bytes-per-visit figure is inferred from the C structs: cache-line reuse,
filter copies, strength arrays, compiler loads and reductions change traffic.
The published profile has no memory-controller or cache-miss counters. The
data and access pattern are inconsistent with a DRAM-bandwidth roofline as the
first model; the useful working hypothesis is a cache-resident walk limited by
the serial compare/accumulate chain and its ability to expose independent
visits. This is a source-and-throughput inference, not a hardware-counter
measurement. The GPU experiment must measure occupancy, memory stalls and
reduction cost before claiming whether device memory latency or arithmetic is
the limiting factor.

## Two separate ceilings

The PLO6 fit is `T(n) ≈ 4.7e-5 · n + 2.58e-7 · n²` seconds. At `n = 2,000`,
the term linear in `n` is about 0.094 s. It combines the per-river hand
evaluations, the table they fill and the river filter; the fit does not split
those costs. Treat 0.09 s as an **upper bound on everything that scales with
`n`**, not as the measured evaluator-precompute time. Even removing that whole
term from a 1.13 s call gives at most about 1.09× speedup. An evaluator kernel
alone cannot meet a 2× end-to-end gate.

The pair walk consumes about 92% of the terminal call: roughly 50.8 million
visits at about 20–22 ns each. A useful device walk must sustain roughly 90
million visits/s (about 11 ns/visit) **after** payoff reduction and transfers
to reach the optimistic 2× rate target. This rate is a necessary diagnostic,
not acceptance by itself: the full measured turn call, including filtering,
pre-compute, launch, transfer, synchronization and reduction, must be at least
2× faster than the CPU terminal. A faster isolated evaluator or kernel does
not pass the gate.

## Quality and benchmark protocol

1. Run the three cases above, with PLO6/2,000 as the predeclared primary case.
   Preserve the same board, weighted ranges, 48-river chance space, betting
   payoff, seed and solver configuration. Use three paired runs at the same
   machine load and report every result and the median. Measure the serial CPU
   path and the existing eight-lane CPU river control on every case before
   introducing a device path.
2. Before timing solver quality, compare CPU and device terminal outputs on
   every value in the fixed fixture. Require the exact fingerprint where the
   computation order is unchanged; otherwise require the existing documented
   mass/value tolerance and report the maximum absolute and scale-relative
   residual. The CPU deal walk remains the reference.
3. If a candidate changes a solve, compare frozen average strategies at the
   same iteration/checkpoint and on the same game. Evaluate both with the same
   independent CPU exact best-response evaluator. Report NashConv and
   exploitability as a percentage of the declared pot. The strategy-quality
   criterion is no more than `1e-6` pot additional exploitability versus the
   CPU run, and both evaluations must pass the oracle's own residual checks.
   This comparison is unavailable for the PLO6 gate until that oracle covers
   its game; terminal fingerprints cannot substitute for it. Do not compare
   regret totals or raw GPU throughput as a quality measure.
4. Time the entire terminal call, including filter, pre-compute, pair walk,
   reduction, host/device copies, synchronization and any per-call setup.
   Report one-time context creation separately and show its amortization; do
   not omit it when the usage pattern creates a context per solve. Keep solve,
   certification and report-generation time separate. Apply the same timing
   boundary to the serial CPU and eight-lane CPU control.
5. Record visits/s, time by stage, transfer bytes and time, kernel time,
   reduction time, peak host/device memory, device and driver, compiler/build
   flags, batch size, seed, load and fingerprint. The CPU and GPU denominator
   is the full 1.112–1.121 s PLO6/2,000 terminal call, not a kernel timing.

## Decision rule

**Go** only after the PLO6 strategy-quality oracle is available, and only if a
prototype stays behind the existing compute/evaluator port, keeps CUDA
optional and CPU builds unchanged, passes terminal parity and the CPU
best-response quality criterion, and demonstrates at least 2× median
end-to-end speedup over the serial CPU baseline on PLO6/2,000 across the three
paired runs. It must also beat the eight-lane CPU control end to end on that
same case; report the serial and eight-lane ratios separately. The neighbor
cases must also pass correctness and show their end-to-end times against both
CPU controls.
The first candidate should parallelize the blocker-aware pair walk and its
reduction; evaluator-only work cannot satisfy this gate.

**No-go** is a valid result if the full-call speedup misses 2×, the quality
criterion fails, device transfers/reduction erase the gain, or the CPU-only
build or port boundary regresses. Record the measured bottleneck and stop
before adding a production kernel. Do not move the threshold after seeing the
results or promote isolated kernel throughput to an end-to-end claim.

## Historical baseline

The 0.72–1.05 µs per-visit cost and 53.94 s PLO6/2,000 turn are **pre-design-A
history only**. Design A moved combo evaluation out of every pair visit and
reduced the same fixed case to 1.112–1.121 s. Do not use the historical figure
to size a new kernel or to claim the GPU opportunity is 40× larger than it is.

## Reproduction sources

- CPU turn profile and fingerprint: [`plo_turn_pair_walk.md`](plo_turn_pair_walk.md).
- Turn scaling, fit, range sizes and exactness: [`plo_turn_scalability.md`](plo_turn_scalability.md).
- GPU batch API: `include/poker_eval/gpu/eval_batched_gpu.h` and
  `src/gpu/eval_batched_cuda.c` / `src/gpu/eval_batched_opencl.c`.
- Legacy GPU-CFR adapter: `src/gpu/gpu_cfr_adapter.c` and
  `src/gpu/gpu_cfr_cuda.cu`.
- Solver v3 GPU adapter: `src/solver/adapters/evaluator_gpu.c`.
