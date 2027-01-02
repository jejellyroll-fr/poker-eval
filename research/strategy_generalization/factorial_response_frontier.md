# Conditional response frontier at matched call rates

For each frozen structural pair, this audit bounds the high-minus-low
conditional call probability at every shared pre-removal call rate. Each
opponent hand has a call probability between zero and one. The rate is
weighted by the common unconditioned range.

The objective is linear in those probabilities. Sorting hands by the
conditional-difference coefficient divided by pre-removal mass yields the
upper frontier. Sorting in the opposite order yields the lower frontier.
Filling each hand in order, with a fractional allocation at the boundary,
attains every point on the resulting piecewise-linear curves.

The [report](results/factorial-response-frontier-v1.json) covers 72 pairs.
At a shared pre-removal rate of 0.5, all 24 pairs in each split permit a
nonzero interval. The largest absolute endpoints across pairs are 0.5429
for development, 0.5161 for validation and 0.4865 for final-test structural
declarations. These are attainable bounds under the shared-response model,
not observed responses or economic results.

The six negative controls remain outside the pairs. The audit checks the
pinned outcome-blind fixture and does not run a solver or inspect final-test
outcomes.

```sh
python3 research/strategy_generalization/factorial_response_frontier.py \
  --fixture research/strategy_generalization/fixtures/prospective-economic-factorial-v21-physical-generation-6.json \
  --output /tmp/factorial-response-frontier.json
python3 -m unittest discover -s tests -p test_factorial_response_frontier.py
```
