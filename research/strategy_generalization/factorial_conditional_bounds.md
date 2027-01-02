# Conditional response bounds for matched pairs

The [report](results/factorial-conditional-bounds-v1.json) measures potential
differences in call probability after conditioning on compatible opponent hands.
For each hand, subtract its low-blocker conditional weight from its
high-blocker conditional weight. Multiply by a shared call probability in
the interval [0, 1]. Summing negative and positive coefficients gives the
attainable lower and upper bounds. The calculation is repeated for each
showdown class using joint call-and-class probability.

The total call interval equals plus or minus the compatible-distribution
total variation. All 24 pairs in each split have nonzero potential. This
does not establish that a frozen opponent uses a distinguishing response.
The class intervals are jointly attainable when per-hand probabilities can
vary independently. The six abstention controls remain outside the pairs.

The audit reads the pinned physical fixture and independent rank oracle.
It does not evaluate native responses or economic outcomes.

```sh
python3 research/strategy_generalization/factorial_conditional_bounds.py \
  --fixture research/strategy_generalization/fixtures/prospective-economic-factorial-v21-physical-generation-6.json \
  --output /tmp/factorial-conditional-bounds.json
python3 -m unittest discover -s tests -p test_factorial_conditional_bounds.py
```
