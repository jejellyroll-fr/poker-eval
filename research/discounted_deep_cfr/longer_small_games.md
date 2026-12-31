# Longer small-game experiment

The [24-run snapshot](results/longer-small-games-v1.json) uses 100 iterations,
200 trajectories per player per iteration, 20 advantage and value steps, 500
average-policy steps, batch size 64, three hidden layers and two seeds.
Both variants use alpha 2, epsilon 0.6 and argmax fallback. The predictive
network is reinitialized before each fit. The strategy and value buffers each
have capacity 10,000.

The [independent audit](results/longer-small-games-audit-v1.json) checked all
24 frozen exports against sequence-form best-response LPs. The largest
absolute discrepancy from OpenSpiel exploitability was 3.99e-8.

| Game | Discounted learned | Discounted zero | Predictive learned | Predictive zero |
| --- | ---: | ---: | ---: | ---: |
| Kuhn | 0.01601 | 0.01497 | 0.01195 | 0.01587 |
| Leduc | 0.08691 | 0.08436 | 0.09369 | 0.08726 |
| Liar's Dice | 0.05427 | 0.08292 | 0.04793 | 0.09096 |

Values are median normalized exploitability, lower is better. Compared with
the corresponding two seeds in the shorter three-layer experiment, all
12 medians improved. Training iterations, traversal counts and optimizer
steps all increased, so the improvement cannot be attributed to one change.
Two seeds are insufficient to establish a reliable ranking of the variants.

Median training, average/export and exact BR time combined was 15.16 s for
Kuhn, 24.14 s for Leduc and 20.15 s for Liar's Dice. Median peak process RSS
was 293.1, 320.1 and 297.1 MiB respectively on the recorded host. These
figures exclude interpreter startup and the separate LP audit. Per-run
timings, checkpoint size and root-estimator moments are in the snapshot.

```sh
python research/discounted_deep_cfr/compare.py --output /tmp/longer-small \
  --alpha 2 --epsilon 0.6 --regret-fallback argmax --reset-instant \
  --hidden-layers 3 --iterations 100 --traversals 200 --train-steps 20 \
  --value-steps 20 --average-steps 500 --batch-size 64 --seeds 1 2
python research/discounted_deep_cfr/audit_exports.py --results /tmp/longer-small
```

The paper uses substantially larger training budgets and different network
initialization. This experiment does not reproduce its published convergence
curves or certify production performance.
