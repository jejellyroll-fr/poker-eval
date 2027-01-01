# Local action values on the original PLO game

The bounded turn/river fixture can report every original information set's
legal action values for a trained, lifted policy. Values use the acting
player's utility in BB and freeze all continuation policies. The report
includes the private cards, public history, abstract mapping, action
probabilities, own reach, counterfactual reach and on-policy reach.

Counterfactual reach includes joint chance and the other player's action
probabilities. The conditional values divide the accumulated counterfactual
values by that reach. A zero counterfactual reach yields null values and
gaps. Zero on-policy reach alone does not make the values undefined.
Removed opening actions remain available to the diagnostic and have zero
probability under the lifted policy.

The report also evaluates global unilateral deviations separately using the
original-game response evaluator. Local losses may overlap along a path and
their sum is not a global exploitability certificate.

```sh
python3 -m research.abstraction_eval.plo_local_gaps \
  --cards 6 --mode combined --iterations 100 --output /tmp/plo-local-gaps.json
python3 -m unittest research.abstraction_eval.test_plo_local_gaps
```

The finite fixture uses the declared turn and river cards and one pot bet
per street. It does not evaluate the full deck or certify preflop play.
