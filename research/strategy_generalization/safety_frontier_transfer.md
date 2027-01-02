# Transfer of the frozen safety frontier

The [report](results/safety-frontier-transfer-v3.json) constructs the training
frontier from the pinned semantic holdout evidence. Its two generators span
the reported segment. The script scores every mixture on that segment in the
second context without refitting. It finds changes in the active affine
regret and downside constraints by exact rational intersections.

The training downside uses the two named stress models relative to r0. The
held-out context has different opponents, so its downside uses all available
held-out models relative to r0. Nominal EV weights model IDs uniformly within
each context. These quantities have different model scopes.

The report lists all active constraints at each knot, including ties. It also
reconstructs the training frontier for the uniform prior and each point-mass
prior, then scores their generators on held-out data. These are sensitivity
cases and do not cover every possible prior.

For the frozen uniform-prior frontier segment, V3 additionally gives the exact
minimum and maximum nominal EV over all model priors at every mixture weight.
The model EV lines and envelope breakpoints identify which models attain
those bounds. These bounds do not reoptimize the frontier for each prior.

The archived segment has one active-constraint interval. Across it, held-out
nominal EV is approximately -0.4861 chips, worst regret 0.1559 chips and
downside relative to r0 is zero. This does not imply the policies are
equivalent in other contexts. The experiment is retrospective.

```sh
R=research/strategy_generalization/results
python3 research/strategy_generalization/safety_frontier_transfer.py \
  --source "$R/safety-semantic-holdout-v1/report.json" \
  --output /tmp/safety-frontier-transfer.json
python3 -m unittest discover -s tests/game_theory -p test_safety_frontier_transfer.py
```

The input digest and frozen score certificates are checked. CRLF and LF
line endings are normalized before hashing the source. The source
root-EV and native certificate audit is documented in
[safety root-EV audit](safety_root_ev_audit.md).

## Independent verification

The standalone certificate checker recomputes scores directly from the pinned
source using rational arithmetic. It checks mixture distributions, risk
constraints at knots and throughout each interval, all-prior EV lines and
envelopes, and scores for the reported sensitivity generators. Affine
dominance at both endpoints establishes dominance throughout each interval.
It verifies the reported segment and scores, and does not establish that the
generators form the complete optimal frontier.

```sh
R=research/strategy_generalization/results
python3 research/strategy_generalization/safety_frontier_certificate.py \
  --source "$R/safety-semantic-holdout-v1/report.json" \
  --report "$R/safety-frontier-transfer-v3.json"
python3 -m unittest discover -s tests/game_theory -p test_safety_frontier_certificate.py
```
