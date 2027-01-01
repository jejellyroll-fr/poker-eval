# Hybrid intervention budgets

This retrospective audit compares the eight subsets of A, B and C on the same PLO4 river fixture. Each candidate is a complete frozen policy. A budget limits the number of intervention types in every selected policy, including when policies are randomized before a hand. The three control policies have no declared intervention cost and are excluded from this budget comparison.

## Decision identities

| Intervention | Node | Ordered hero combo | Hand |
| --- | ---: | ---: | --- |
| A | 0 | 2 | AcAhKcKh |
| B | 3 | 0 | 5c5d4h2c |
| C | 3 | 3 | 9h9d7s7h |

These are fixture-specific identities. They do not define a transferable semantic rule. The audit checks that each intervention retains its identity across subsets and models, that root EVs agree, and that marginal deltas equal the difference after reverting only that intervention. It independently recomputes pair and three-way interactions by inclusion and exclusion. The ledger reports reach per intervention, which cannot be summed as unique coverage.

## Selection

Every budget uses the same oracle, the best root EV among all eight subsets for each model. The report includes nominal, pure minimax, mixed minimax and regret-capped nominal selections. The mixed minimax calculation uses exact rational vertex enumeration. The constrained nominal calculation uses the checked primal/dual selector. Priors weight either model IDs equally or identical recorded policy identities equally. Registry identities use behavioral hashes and historical identities use full policy hashes.

For the frozen historical and registry matrices, budget zero has worst regret 1.552239 chips and cannot meet the illustrative 0.6-chip cap. Budgets one through three achieve 0.534682 chips mixed minimax regret using A and none. Additional interventions do not improve that objective on these matrices. Results do not establish that the same rule transfers to another context.

## Reproduce

```sh
python3 research/strategy_generalization/hybrid_complexity_frontier.py \\
  --historical research/strategy_generalization/results/hybrid-policy-discovery-v4/hybrid-policy-ev-matrix-v4.json \\
  --registry research/strategy_generalization/results/hybrid-policy-discovery-v4-registry-v2/hybrid-policy-ev-matrix-v4.json \\
  --config research/strategy_generalization/fixtures/hybrid-complexity-frontier-v1.json \\
  --output /tmp/hybrid-complexity-frontier.json
python3 -m unittest discover -s tests/game_theory -p test_hybrid_complexity_frontier.py
```

The configuration pins both source digests. Native hybrid certificates are checked by the existing matrix loader. Both families share a fixture and opponent models. Neither is a held-out test. Prospective semantic transfer and population profitability remain unverified.
