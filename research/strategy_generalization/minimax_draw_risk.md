# Risk of a frozen minimax policy draw

The [report](results/minimax-draw-risk-v1.json) measures regret across the
complete-policy draws of the [frozen minimax selection](results/minimax-semantic-holdout-v1/report.json).
For each declared opponent model it reports the draw mean, variance, worst
realized regret, probability of exceeding one chip, and the mean of the worst
20% of draws. The tail calculation splits probability at the boundary.

The training worst-model mean is about 0.918 chips. The worst-model tail mean
is about 4.592 chips. If the opponent may choose a model after observing the
draw, the expected regret is about 1.837 chips. On the second context all three
values are about 0.156 chips. These quantities describe the finite declared
matrices and the policy randomization. They do not estimate population risk.

```sh
R=research/strategy_generalization/results
python3 research/strategy_generalization/minimax_draw_risk.py \
  --source "$R/safety-semantic-holdout-v1/report.json" \
  --selection "$R/minimax-semantic-holdout-v1/report.json" \
  --threshold 1 --tail-mass 1/5 --output /tmp/minimax-draw-risk.json
python3 -m unittest discover -s tests/game_theory -p test_minimax_draw_risk.py
```

The threshold is a strict exceedance in chips. Variance is in chips squared.
The source report and selection identities are checked before evaluation. The
training matrix digest, exact independent minimax bound and nominal-EV
certificate are also checked. This verifies the frozen selection against the
declared matrix, without re-evaluating the underlying poker policies.
