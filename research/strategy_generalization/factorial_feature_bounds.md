# Matched blocker feature bounds

This outcome-blind audit measures whether the v2.1 matched pairs could
distinguish blocker-aware features. It uses the frozen physical generation 6
fixture and the independent PLO4 rank oracle. Each pair has identical board,
exact hero rank and unconditioned opponent range.

For each weaker, tied or stronger opponent holding, the audit computes its
weight divided by the total pre-removal range mass. Its coefficient is positive
when only the high-blocker hand removes it and negative when only the
low-blocker hand removes it. Removal by both hands cancels. Multiplying each
coefficient by an arbitrary shared per-hand call probability in [0,1] gives
the high-minus-low removed call mass. The sum of negative coefficients is the
minimum and the sum of positive coefficients is the maximum.

These are attainable bounds under the stated unconstrained response model.
They do not measure the actual response of a native policy. Equal exact ranks
also make category strength and within-category rank identical under a shared
board reference. The unconditioned call frequency is identical when the same
opponent response rule is used for both variants.

In each split, 23 of 24 pairs can differ in weaker-call removed mass and 7 can
differ in stronger-call removed mass. Tie-class potential occurs in 4
development, 1 validation and 3 final-test pairs. No candidate EV, native
response, policy selection or final-test outcome was evaluated.

## Reproduce

```sh
python3 research/strategy_generalization/factorial_feature_bounds.py \
  --fixture research/strategy_generalization/fixtures/prospective-economic-factorial-v21-physical-generation-6.json \
  --output /tmp/factorial-feature-bounds.json
python3 -m unittest discover -s tests -p test_factorial_feature_bounds.py
```

The output path must be new. The fixture digest and outcome-blind state are
checked before analysis.
