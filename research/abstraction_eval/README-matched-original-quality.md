# Matched original-game quality

Run from the repository root with NumPy installed

```sh
OPENBLAS_NUM_THREADS=1 python3 -m research.abstraction_eval.matched_original_quality
OPENBLAS_NUM_THREADS=1 python3 -m unittest research.abstraction_eval.test_matched_original_quality
```

The [recorded curves](matched_original_quality_results.json) use the fixed
weighted PLO4/5/6 river fixtures from [the river lift experiment](README-plo-river.md).
Each seat has three hands, with seven legal joint deals. The pot is 10 BB,
the only bet is 10 BB, each seat has contributed 5 BB, and rake is zero.
Identity, card-only, action-only and combined policies use the same original
game. The specification and its SHA-256 are included in each run.

Simultaneous regret matching operates on the abstract pure-plan matrix.
At each checkpoint the average mixed plans are converted to behavioral
policies, lifted to all original rows, and checked by enumerating original
pure responses. Off-tree opening bets have explicit zero probability and
responses remain defined. Zero-own-reach abstract rows use the documented
uniform convention. The direct original tree replay must agree with the
abstract matrix value.

The identity policy is lossless. The other modes remove distinctions in
cards or actions. A PLO4 test compares identity against the exact LP within
0.02 BB for value and original NashConv. The card-only fixture also checks
that a small internal gap can coexist with more than 1 BB of original
NashConv. Fingerprints include ranks and evaluator source hashes.

Targets are 0.5, 0.1 and 0.02 BB original NashConv. A hit is the first
**observed** checkpoint meeting the target. An absent hit is censored at
20,000 iterations. Speed ratios are reported only when both the candidate
and identity reach the same target. Timing is one local run and will vary.
Solve time excludes preprocessing and checkpoint evaluation. Matrix and
regret/average array sizes exclude Python objects and process RSS.

At 20,000 iterations, identity reaches 0.0132, 0.0176 and 0.0132 BB for
PLO4/5/6 respectively. Card-only reaches 1.6324, 1.8741 and 1.6324 BB.
Action-only reaches 3.4394, 2.9688 and 3.4394 BB. Combined reaches 3.7789,
2.9688 and 3.7789 BB. None of the three abstractions reaches the declared
targets in these fixtures, despite small internal gaps. No matched-quality
speedup is established for them.

These are finite single-bet river experiments. Full ranges, turn play,
peak process memory and production solver speed are outside this result.
