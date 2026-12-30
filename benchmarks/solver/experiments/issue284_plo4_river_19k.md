# Issue #284 — PLO4 river, 19,000 combos per seat

This campaign measures the simple, single-size HU river tree. Each seat
uses the same deterministic, board-legal sample of 19,000 distinct hands,
each with weight 1. The joint distribution excludes overlapping hands and
is normalized by the ordered compatible weight recorded in the evidence.
The boards, pot, stack and bet sizes are the existing K9, A7 and QJ
fixtures in `plo4_time_to_target.py`. There are no dead cards beyond the
board, no rake, and no raises. Seat 1 acts first. The legal tree allows
check or one declared bet, followed by fold or call when facing a bet. Check-check and calls go to showdown. The solver
averages its strategy over iterations. The lane uses one CPU thread and
requests f64 storage. The native lane reports f32 strategy and f64 updates.

The reported metric is half the sum of unilateral best-response gains,
divided by the initial pot and multiplied by 100. The lane reports exact
BR for this finite game. The results do not certify the full PLO4 range.
One mbb/game is 0.002 chips with the declared big blind of 2. Checkpoint
times include solve and BR evaluation. A target is observed at the first
checkpoint at or below it; the preceding checkpoint provides the bracket.
Unreached targets are censored at the final checkpoint. Summary timings
include reached seeds only. Peak RSS is the process high-water mark.

## Reproduce

From the repository root, build a Release executable and run the campaign.

```sh
cmake -S . -B /tmp/poker-build-284 -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTS=OFF -DBUILD_EXAMPLES=OFF
cmake --build /tmp/poker-build-284 --target pe-plo4-lane-a
python3 benchmarks/solver/plo4_time_to_target.py \
  --solver /tmp/poker-build-284/tools/pe-plo4-lane-a \
  --spot k9_certified,a7_dry,qj_wet --methods cfr,dcfr,dcfr_hs30 \
  --seeds 11,23,37 --combos 19000 --fixed-horizon \
  --iterations 1000 --interval 50 --output /tmp/issue284-19k.json
python3 benchmarks/solver/plo4_river_evidence.py /tmp/issue284-19k.json /tmp/issue284-19k-evidence
```

The packager reconstructs each explicit weighted range and checks its
canonical hash against both native seat hashes. Each compressed range lists
numeric card masks in canonical order, with card index equal to rank index
plus 13 times suit index. Ranks are `23456789TJQKA` and suits are `cdhs`.
The original campaign includes all checkpoints and timing components.

## Results

The Release binary was built from `c0178c139db967aa4837d7107930b487da0a331c`.
The binary hash and host details are in the evidence. All 27 runs reached
1,000 iterations. Times below include verification and are medians of
the seeds that reached 0.1%. A dash means no seed reached the target.

| Board | Method | Reached 0.1% | Median seconds |
| --- | --- | ---: | ---: |
| k9_certified | cfr | 0/3 | — |
| k9_certified | dcfr | 0/3 | — |
| k9_certified | dcfr_hs30 | 3/3 | 58.73 |
| a7_dry | cfr | 3/3 | 66.83 |
| a7_dry | dcfr | 3/3 | 71.43 |
| a7_dry | dcfr_hs30 | 3/3 | 48.42 |
| qj_wet | cfr | 0/3 | — |
| qj_wet | dcfr | 0/3 | — |
| qj_wet | dcfr_hs30 | 3/3 | 57.87 |

No run reached 0.01% or 0.005%. Peak RSS ranged from 50.9 to 56.3 MiB.
BR accounted for 15.8–18.9% of measured checkpoint time. These are
machine-specific observations. The compressed campaign retains all 20
checkpoints per run and the evidence includes target brackets and censoring.

## Scope and remaining work

This is the simple-tree scaling follow-up. Weighted multi-size trees and
independent certification under #629 and #632 require separate measurements.
The PLO5/PLO6 campaign and external comparisons remain open. No external
solver equivalence is inferred from board names or this campaign.
