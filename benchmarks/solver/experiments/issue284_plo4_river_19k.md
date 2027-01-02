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
python3 benchmarks/solver/plo4_time_to_target.py \
  --solver /tmp/poker-build-284/tools/pe-plo4-lane-a \
  --spot k9_certified,a7_dry,qj_wet --methods dcfr_hs15 \
  --baseline-method dcfr_hs15 --seeds 11,23,37 --combos 19000 --fixed-horizon \
  --iterations 1000 --interval 50 --output /tmp/issue284-hs15.json
python3 benchmarks/solver/plo4_river_evidence.py /tmp/issue284-19k.json \
  /tmp/issue284-19k-evidence --supplement /tmp/issue284-hs15.json
```

The packager reconstructs each explicit weighted range and checks its
canonical hash against both native seat hashes. Each compressed range lists
numeric card masks in canonical order, with card index equal to rank index
plus 13 times suit index. Ranks are `23456789TJQKA` and suits are `cdhs`.
The original campaign includes all checkpoints and timing components.

For paired comparisons, use the fixed-horizon report with explicit seeds:

```sh
python3 -m benchmarks.solver.plo4_paired_targets /tmp/issue284-19k.json \
  --spots k9_certified a7_dry qj_wet --methods dcfr cfr dcfr_hs30 \
  --seeds 11 23 37 --baseline dcfr
```

This compares matching range hashes, game settings, precision and thread
counts for each seed. It reports the median and range of paired speed ratios
only when every requested seed has an exact-BR checkpoint at the target.
Missing, censored and unverified pairs retain their status. Solve and elapsed
ratios are separate, and checkpoint crossings are never interpolated.
The command above reads one campaign. It excludes the separately measured
HS-DCFR(15) supplement.

## Results

The Release binary was built from `c0178c139db967aa4837d7107930b487da0a331c`.
The original 27 runs and the nine supplemental HS-DCFR(15) runs use the
same binary hash and matched game identities. The supplement was measured
separately, so wall-clock differences may also reflect machine conditions.
All runs use a 1,000-iteration horizon. Both full campaigns retain all 20
checkpoints per run. Target times are observed at checkpoints and are never
interpolated.

For HS-DCFR, let `u = min(t / 1000, 1)` with iteration `t` starting at 1.
The exponents are `alpha = 1 + 3u`, `beta = -1 - 2u` and
`gamma = g - 5u`, where `g` is 15 or 30. The archive records the
resolved exponents at each checkpoint. Fixed DCFR uses `(1.5, 0, 2)`.

HS-PCFR+ is outside this DCFR schedule comparison. Both named variants
completed a 512-combo, two-iteration lane probe with exact BR; they have
no 19k measurements in this campaign. No claim about their 19k performance
or unsupported status is made.

The table reports median seconds among seeds reaching 0.1% of the pot.
Solve and BR are cumulative at the first qualifying checkpoint. Combined
time is the checkpoint elapsed time, including verification. The medians
are computed independently and need not sum exactly. A dash means no seed
reached the target. Peak RSS and target brackets are recorded per run.

| Board | Method | Reached | Solve s | BR s | Combined s |
| --- | --- | ---: | ---: | ---: | ---: |
| k9_certified | cfr | 0/3 | — | — | — |
| k9_certified | dcfr | 0/3 | — | — | — |
| k9_certified | dcfr_hs15 | 0/3 | — | — | — |
| k9_certified | dcfr_hs30 | 3/3 | 49.39 | 0.54 | 58.73 |
| a7_dry | cfr | 3/3 | 56.00 | 0.59 | 66.83 |
| a7_dry | dcfr | 3/3 | 59.90 | 0.60 | 71.43 |
| a7_dry | dcfr_hs15 | 3/3 | 51.93 | 0.59 | 61.91 |
| a7_dry | dcfr_hs30 | 3/3 | 40.67 | 0.58 | 48.42 |
| qj_wet | cfr | 0/3 | — | — | — |
| qj_wet | dcfr | 0/3 | — | — | — |
| qj_wet | dcfr_hs15 | 3/3 | 58.81 | 0.56 | 385.85 |
| qj_wet | dcfr_hs30 | 3/3 | 48.57 | 0.60 | 57.87 |

## Scope and remaining work

This is the simple-tree scaling follow-up. Weighted multi-size trees and
independent certification under #629 and #632 require separate measurements.
The PLO5/PLO6 campaign and external comparisons remain open. No external
solver equivalence is inferred from board names or this campaign.

## Paired report quality checks

The paired-target report checks each checkpoint's two best-response gaps
against NashConv and verifies the conversion to milli-big-blinds per game.
When present, the percentage of pot must agree with the same conversion.
Missing or inconsistent evidence makes the run unverified, including when
an earlier checkpoint appeared to reach a target. Speed ratios require all
declared seed pairs to be comparable and to reach the target.

These checks validate report arithmetic. They do not independently reproduce
the best-response computation or establish full-range quality.
