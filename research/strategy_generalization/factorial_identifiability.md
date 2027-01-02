# Structural identifiability of matched blocker pairs

This outcome-blind diagnostic audits physical generation 6 of the v2.1 factorial fixture. It reads card and range declarations only. It does not execute native solvers, evaluate candidate EVs or inspect held-out outcomes.

For each matched pair it independently ranks every PLO4 hand using exactly two private cards and three board cards. It checks the equal hero rank, common unconditioned opponent range, matching context fields, positive compatible mass and the declared high/low removal order. It reports removed and compatible mass by showdown class and the total variation between the two normalized compatible opponent distributions.

For any shared opponent response rule with probabilities in [0,1] at the same observed action history, the absolute difference in response probability is bounded by the combo total variation. The bound is attainable over arbitrary such rules. It does not establish that the frozen opponent actually uses a distinguishing response. Showdown-class total variation measures a narrower difference in class composition.

## Results

All 72 positive pairs have positive combo variation. Showdown-class variation is positive for 11 of 24 development pairs, 11 of 24 validation pairs and 10 of 24 final-test pairs. These counts describe structural declarations only. Six negative controls have no declared selector scope. No realized intervention or action-response coverage is established here.

Native action support, frozen opponent responses, cross-split leakage checks, matched feature budgets and prospective economic outcomes remain separate requirements. A positive structural bound cannot identify a causal blocker effect. This audit does not change the frozen protocol or authorize a final-test run.

## Reproduce

```sh
python3 research/strategy_generalization/factorial_identifiability.py \\
  --fixture research/strategy_generalization/fixtures/prospective-economic-factorial-v21-physical-generation-6.json \\
  --sha256 840720cba3f617bfacd508570b6451ebedabf6c1193ef7c234d0f1879347cdd2 \\
  --output /tmp/factorial-identifiability.json
python3 -m unittest discover -s tests -p test_factorial_identifiability.py
```

The report binds the physical fixture and independent rank-oracle source hashes. The fixture uses one hero combo per context. The matched pair comparison preserves exact made-hand rank, and any remaining differences between private cards are potential confounders.

Before ranking, the audit also rejects board overlap under any of the 24 suit
permutations and reuse of a normalized weighted opponent range under suit
permutation across splits. This checks physical card identities independently
of declared family IDs. Native checkpoint ancestry and exported policy identity
remain separate preflight requirements.
