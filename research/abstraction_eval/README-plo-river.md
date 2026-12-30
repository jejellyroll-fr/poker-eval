# PLO river policy lifts

Run the bounded experiment with

```sh
OPENBLAS_NUM_THREADS=1 python3 -m research.abstraction_eval.plo_river_lift --all
OPENBLAS_NUM_THREADS=1 python3 -m unittest research.abstraction_eval.test_plo_river_lift
```

NumPy and SciPy with HiGHS are required. The recorded 12 cases are in
[plo_river_lift_results.json](plo_river_lift_results.json). Each case
contains concrete weighted ranges, bucket mapping, a complete lifted
behavioral policy, zero-own-reach rows and the original-game gains.

The original game is heads-up PLO4/5/6 high on a fixed river board.
The pot is 10 BB, the only bet is 10 BB, and each player contributed
5 BB before the river. There is no rake or raise. Compatible private
hands are weighted by the product of their priors and normalized.
Showdowns use exactly two hole cards and three board cards.

Identity retains each hand and action. Card abstraction groups the
strongest hand separately from the other two hands for each seat.
Action abstraction removes the opening OOP bet. Combined applies both.
All histories have explicit lifted rows, including responses to an
off-tree opening bet. For zero own reach, the behavioral conversion
uses a uniform row and records it. The original-game best responses
enumerate all pure plans after aggregating hidden hands.

The finite normal-form LP checks the abstract gap. A separate direct
tree replay checks the lifted value, and unrestricted original-game
responses measure each player's deviation gain. These gains may be
positive even when the abstract gap is zero. The result is limited to
these small fixtures and the declared single-bet tree. It provides
no certificate for a full PLO range or for turn play.
