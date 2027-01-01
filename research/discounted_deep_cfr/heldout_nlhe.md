## Held-out weighted NLHE transfer

`evaluate_transfer.py` restores only the average-policy networks from matched
training runs. It checks each source export and evaluates on a different board
with either shared or disjoint private hands. Rules and observation dimensions
must match. Each target exports a frozen policy, exact best-response value,
network forward and export timings. The summary records checkpoint hashes,
training costs, memory and variation across seeds. See [weighted NLHE training](weighted_nlhe.md) for the matched comparison commands.

After running the matched experiment, evaluate one variant and baseline as follows.
Use the other variant and baseline names to repeat the experiment. Output must
be empty and the ACPC module must be available on `PYTHONPATH`.

```sh
f=research/sequence_form/fixtures
d=/tmp/discounted-nlhe
python research/discounted_deep_cfr/evaluate_transfer.py \
  --artifact "$d/game-0-discounted-learned-1" \
  --artifact "$d/game-0-discounted-learned-2" \
  --artifact "$d/game-0-discounted-learned-3" \
  --source-fixture "$f/weighted_nlhe_river_v1.json" \
  --target-fixture "$f/weighted_nlhe_river_heldout_board_v1.json" \
  --target-fixture "$f/weighted_nlhe_river_heldout_ranges_v1.json" \
  --output /tmp/discounted-heldout
```

The snapshots contain three seeds for each variant and baseline. The table
reports mean normalized exploitability and sample standard deviation.

| Variant | Baseline | New board, shared hands | New board, new hands |
| --- | --- | ---: | ---: |
| Discounted | Learned | 0.046627 ± 0.004057 | 0.046548 ± 0.005241 |
| Discounted | Zero | 0.046757 ± 0.004184 | 0.046654 ± 0.005319 |
| Predictive | Learned | 0.046808 ± 0.004110 | 0.046727 ± 0.005278 |
| Predictive | Zero | 0.046776 ± 0.004161 | 0.046682 ± 0.005320 |

The independent sequence-form LP agreed with OpenSpiel on all 24 target
exports within 1e-6. The standard deviations describe seed variation on a
single held-out synthetic board. Both variants remain **no-go for production**.
Broader splits, matched compute and tractable PLO validation remain necessary.
