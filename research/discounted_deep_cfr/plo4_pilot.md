## Bounded PLO4 pilot

`reproduce_plo4.py` uses the private-card-safe tensor adapter for the weighted
PLO4 one-street oracle. The discounted and predictive variants use the same
alpha and step budgets. Each run restores its average-policy checkpoint and
compares the exported policy against the independent sequence-form LP.

```sh
f=research/sequence_form/fixtures/weighted_plo4_showdown_v1.json
python research/discounted_deep_cfr/reproduce_plo4.py --fixture "$f" \
  --street turn --variant predictive --baseline learned --variance-check \
  --seed 1 --output /tmp/plo4-predictive-turn
python -m unittest research.discounted_deep_cfr.test_plo4
```

The [snapshot](results/plo4-bounded-v1.json) contains 24 runs over turn and
river, both variants, learned and zero baselines, and three seeds. Defaults
were 10 iterations, 20 traversals per player, three training and value steps,
30 average steps, batch size 8, hidden size 32 and alpha 2.0. The table gives
mean normalized exploitability and sample standard deviation.

| Street | Variant | Learned | Zero |
| --- | --- | ---: | ---: |
| Turn | Discounted | 0.136106 ± 0.031106 | 0.131779 ± 0.026219 |
| Turn | Predictive | 0.123053 ± 0.021281 | 0.122946 ± 0.019958 |
| River | Discounted | 0.130725 ± 0.033211 | 0.127188 ± 0.030324 |
| River | Predictive | 0.118242 ± 0.025763 | 0.117786 ± 0.024897 |

All 24 policies agreed with the LP within 1e-6. The game has fixed bet units
and one betting street. Each street was trained separately, so these results
do not measure transfer across PLO boards. Both variants remain **no-go for
production** pending broader independent validation and resource comparisons.
