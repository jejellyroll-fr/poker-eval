# Mixed minimax regret with opponent behavior held out

This retrospective experiment fits a mixture on all but one opponent behavior
group, freezes the weights, and evaluates the omitted group. Registry IDs with
the same behavioral policy hash stay together. The candidates are complete
policies selected once before the hand. Regret is measured against the best
declared candidate for each model.

The [report](results/minimax-model-holdout-v1/report.json) uses the certified
[v4 registry matrix](results/hybrid-policy-discovery-v4-registry-v2/hybrid-policy-ev-matrix-v4.json).
It covers nine model IDs in eight behavior groups. Each training optimum is
checked with the independent active-set oracle after removing only dominated
or equivalent training rows. The held-out values never enter the fit.

| Held-out behavior | Training max regret | Held-out EV | Held-out regret | EV delta vs training-selected pure |
| --- | ---: | ---: | ---: | ---: |
| Overfold stress | 0.384333 | 17.063997 | 0.613684 | +0.201951 |
| Check/call passive | 0.427369 | 22.544671 | 0.738911 | -0.738911 |
| Target solver | 0.534682 | 17.741758 | 0.283979 | +0.149219 |
| Underfold stress | 0.534682 | 19.641502 | 0.309248 | -0.309248 |
| Same aggregate, v1 | 0.534682 | 17.690881 | 0.334857 | +0.175953 |
| Certified transfer / category argmax | 0.534682 | 21.731343 | 0.000000 | 0.000000 |
| Same aggregate, v2 | 0.534682 | 17.703280 | 0.322457 | +0.169437 |
| Target mixed fit | 0.534682 | 18.592973 | 0.294790 | -0.294790 |

Values are chips. The equal-behavior mean EV is 19.088801, and the mean delta
against the training-selected pure baseline is -0.080799. The maximum held-out
regret is 0.738911. This experiment provides no evidence of a universal gain.
The candidate family and model set were developed retrospectively on the
same context. The folds overlap in training data and do not support a
population confidence interval. Fresh, lineage-verified contexts remain
necessary for a prospective transfer claim.

```sh
python3 research/strategy_generalization/cross_validate_minimax_regret.py \
  --matrix research/strategy_generalization/results/hybrid-policy-discovery-v4-registry-v2/hybrid-policy-ev-matrix-v4.json \
  --output /tmp/minimax-model-holdout.json
python3 -m unittest discover -s tests -p test_minimax_model_holdout.py
```
