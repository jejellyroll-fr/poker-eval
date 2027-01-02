# Joint risk of policy and opponent-model draws

The [report](results/minimax-joint-risk-v3.json) evaluates the frozen minimax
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

V3 also computes the exact maximum tail mean over all declared model priors.
The report includes an attaining prior and a distribution over tail thresholds
that certifies the upper bound. A mixture of models can have a larger tail mean
than any point prior. The exact support enumeration is limited to small games
and rejects larger inputs rather than reporting an uncertified optimum.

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

## Independent certificate verification

The verifier checks the attaining prior by sorting the joint regret atoms and
integrating the worst declared tail mass. It checks the upper bound by mixing
the threshold bounds and taking the maximum over models. For any prior, the
tail mean is the minimum over thresholds of `t + E[(regret - t)+] / alpha`.
It is therefore bounded above by the threshold mixture, whose maximum over
priors occurs at a point prior. Equality of the two bounds proves optimality
for the supplied finite matrix. The verifier uses rational arithmetic and
does not call the tail optimizer.

```sh
R=research/strategy_generalization/results
python3 research/strategy_generalization/minimax_tail_certificate.py \
  --source "$R/safety-semantic-holdout-v1/report.json" \
  --selection "$R/minimax-semantic-holdout-v1/report.json" \
  --report "$R/minimax-joint-risk-v3.json"
```

The audit binds the report to the source and frozen selection hashes and checks
both training and held-out certificates. It does not validate the underlying
opponent models as population estimates.
