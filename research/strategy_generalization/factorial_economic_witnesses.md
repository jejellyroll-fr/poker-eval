# Witnesses for development economic bounds

The [witness archive](results/factorial-development-economic-witnesses-v1.json)
attains both endpoints of the [development bounds](factorial_economic_bounds.md)
at a shared raw call rate of 1/2. It covers 24 pairs and five bet sizes.
Each witness lists nonzero per-hand call probabilities and a dual rate price.
Unlisted hands fold.

The verifier checks the raw call rate and computes the contrast directly from
fold and call payoffs. Start both bounds with the all-fold contrast plus the
dual rate price times the shared raw call rate. For each hand, subtract the
dual price times its raw mass from the call-minus-fold contrast coefficient.
Add the positive residuals for the upper bound or the negative residuals for
the lower bound. Exact equality with the feasible response certifies each endpoint.
The generated values also match the earlier bound archive.

Witnesses are hypothetical and may differ between sizes and pairs. No native
opponent response, held-out economic outcome or population effect is measured.

```sh
R=research/strategy_generalization
python3 "$R/factorial_economic_witnesses.py" \
  --fixture "$R/fixtures/prospective-economic-factorial-v21-physical-generation-6.json" \
  --bounds "$R/results/factorial-development-economic-bounds-v1.json" \
  --output /tmp/factorial-witnesses.json
python3 -m unittest discover -s tests -p test_factorial_economic_witnesses.py
```
