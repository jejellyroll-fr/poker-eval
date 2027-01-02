# Hybrid intervention attribution

The [report](results/hybrid-shapley-attribution-v2.json) allocates the
full-minus-reference root EV change across the three frozen interventions
for each registry-v2 opponent. It checks the source matrix and its native
certificate bindings before computing the attribution.

The Möbius dividend of a subset is its EV change after subtracting the
dividends of all proper nonempty subsets. Each dividend is divided equally
among its members. The resulting Shapley values equal the average marginal
change over all six intervention orders and sum exactly to the total change.
The report also gives each intervention's minimum and maximum marginal
change and its marginal contribution to the full coalition.

V2 gives the exact range of each allocation and each pairwise allocation
difference over all priors on the declared opponents. It includes uniform
averages and the models attaining each bound. Pairwise differences use the
same opponent for both interventions, preserving their dependence.

Arithmetic is exact on the archived binary64 EVs. Tiny interaction values
can reflect rounding. The attribution describes fixed policies in one
retrospective tree and does not establish transfer or population profitability.

```sh
R=research/strategy_generalization
python3 "$R/hybrid_shapley_attribution.py" \
  --source "$R/results/hybrid-policy-discovery-v4-registry-v2/hybrid-policy-ev-matrix-v4.json" \
  --output /tmp/hybrid-shapley.json
python3 -m unittest discover -s tests/game_theory -p test_hybrid_shapley_attribution.py
```

## Independent attribution certificate

The [checker](hybrid_attribution_certificate.py) verifies the archived report
against the pinned matrix and its existing provenance loader. It computes
Shapley allocations by enumerating all six intervention orders, and dividends
by inclusion-exclusion. It also checks marginal ranges, intervention identities,
and prior extrema with their attaining models. Pairwise bounds use the same
opponent for both allocations.

```sh
R=research/strategy_generalization
python3 "$R/hybrid_attribution_certificate.py" \
  --source "$R/results/hybrid-policy-discovery-v4-registry-v2/hybrid-policy-ev-matrix-v4.json" \
  --report "$R/results/hybrid-shapley-attribution-v2.json"
python3 -m unittest discover -s tests/game_theory -p test_hybrid_attribution_certificate.py
```

The checker verifies attribution of the archived EVs. It does not rerun
native policy evaluation or establish transfer to other trees.
