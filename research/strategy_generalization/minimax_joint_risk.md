# Joint risk of policy and opponent-model draws

The [report](results/minimax-joint-risk-v2.json) evaluates the frozen minimax
policy mixture under hypothetical independent opponent-model priors. Regret is
the difference from the best declared candidate for the selected model.
Scenarios include the uniform prior and each point-mass prior. The range of
mean regret and strict threshold-exceedance probability covers all priors on
the declared finite model set because both quantities are linear in the prior.

The report also gives the mean of the worst 20% of joint outcomes, splitting
boundary atoms, and decomposes variance into expected within-model draw
variance and variance of model-conditional means. Tail means are reported for
the listed scenarios only. The prior is a sensitivity assumption and has not
been estimated from a population.

V2 compares the mixture with every pure candidate tied for best training
worst-case regret. It reports held-out uniform-prior changes in mean, tail
mean and exceedance, alongside the point-prior tail maximum and a conservative
upper bound valid for all priors. The bound can exceed the attainable tail
mean.

With the uniform training prior, mean regret is approximately 0.568 chips,
the worst-tail mean is 2.842 chips and the probability of exceeding one chip
is 6.27%. Across all training priors the mean ranges from 0.196 to 0.918 chips.
The second context has a mean range of approximately 0.025 to 0.156 chips.
The results concern the frozen finite matrices and do not establish deployment
safety or equilibrium.

```sh
R=research/strategy_generalization/results
python3 research/strategy_generalization/minimax_joint_risk.py \
  --source "$R/safety-semantic-holdout-v1/report.json" \
  --selection "$R/minimax-semantic-holdout-v1/report.json" \
  --threshold 1 --tail-mass 1/5 --output /tmp/minimax-joint-risk.json
python3 -m unittest discover -s tests/game_theory -p test_minimax_joint_risk.py
```

The source and selection identities and frozen minimax certificates are checked
before the joint calculation. Variance is in chips squared.
