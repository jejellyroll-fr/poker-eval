# Weighted NLHE training

The neural runner accepts the sequence-form weighted NLHE fixtures with
`--fixture`. The OpenSpiel build must include `universal_poker` and ACPC.
Check `python -c 'import pyspiel; print("universal_poker" in pyspiel.registered_names())'`
in the same environment used for training. Zero-probability chance outcomes
are omitted during traversal and exact best-response evaluation.

From the repository root, generate matched runs in a fresh directory.

```sh
f=research/sequence_form/fixtures
d=/tmp/discounted-nlhe
for seed in 1 2 3; do
  python research/discounted_deep_cfr/reproduce.py \
    --variant discounted --baseline learned \
    --fixture "$f/weighted_nlhe_river_v1.json" --seed "$seed" \
    --output "$d/game-0-discounted-learned-$seed"
done
```

Repeat with `--variant predictive` or `--baseline zero` and distinct output
paths for each configuration. Use the same training budgets across matched
runs. Each directory contains `report.json`, `models.pt` and `policy.json`.
The fixture digest binds the checkpoint to its training game. Follow
[held-out evaluation](heldout_nlhe.md) to evaluate the exported policies.

```sh
python -m unittest research.discounted_deep_cfr.test_transfer -v
```

The round-trip test requires the ACPC-enabled build and skips when it is absent.
