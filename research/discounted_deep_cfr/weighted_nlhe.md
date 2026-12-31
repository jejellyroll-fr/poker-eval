## Matched weighted NLHE experiment

The runner accepts sequence-form weighted NLHE fixtures with an ACPC-enabled
OpenSpiel build. Follow `research/nfsp/README.md` to build the native module
and set `PYTHONPATH` to its directory. The history index, traversal and exact
best responses omit zero-mass chance branches. The full-history index remains
bounded by `--max-nodes` and is unsuitable for large trees.

```sh
python research/discounted_deep_cfr/compare_weighted.py \
  --fixture research/sequence_form/fixtures/weighted_nlhe_river_v1.json \
  --alpha 2.0 --iterations 10 --traversals 20 --seeds 1 2 3 \
  --train-steps 3 --value-steps 3 --average-steps 30 --batch-size 8 \
  --hidden-size 16 --capacity 10000 --output /tmp/discounted-nlhe
```

The [snapshot](results/weighted-nlhe-matched-v1.json) records 12 local runs
with the same alpha and training step budgets. It separates average-network
training, policy export, network forward and exact best-response times. The
predictive network adds computation, so equal step counts do not imply equal
wall time. All 12 exported policies agreed with the independent sequence-form
LP within 1e-6.

| Variant | Baseline | Median normalized exploitability | Mean training seconds including average network |
| --- | --- | ---: | ---: |
| Discounted | Learned | 0.042280 | 0.830 |
| Discounted | Zero | 0.042517 | 0.398 |
| Predictive | Learned | 0.042722 | 1.013 |
| Predictive | Zero | 0.042654 | 0.595 |

The median learned-to-zero root variance ratio on each fixed learned policy
was 0.9451 for discounted and 0.9327 for predictive, across seeds and players.
This tiny synthetic river has very narrow ranges. No scaling decision follows
from these results. Both variants remain **no-go for production** pending
held-out poker evaluations and comparable compute budgets.
