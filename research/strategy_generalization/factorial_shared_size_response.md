# Shared response across bet sizes

This development-only sensitivity analysis requires the same per-hand call
probability at all five sizes within a matched pair. The raw pre-removal call
rate remains 1/2. Responses can differ between pairs. This restriction is a
hypothetical sensitivity assumption and does not model observed opponents.

For fixed calls, the contrast is affine in the bet. Consequently the equally
weighted mean contrast is exactly the contrast at the mean bet. The existing
primal/dual method certifies both endpoints at that bet. The report evaluates
each endpoint's response at every size and records its gap to the independently
optimized bound. Equal weights are illustrative and do not represent reach or
an estimated betting distribution.

In the [archive](results/factorial-development-shared-size-response-v1.json),
the common-response mean bound is tighter than the mean of independent bounds
for 2 of 24 pairs at each endpoint. The mean-over-sizes gaps for those pairs
are 63/520 and 174/2665 chips. At pot size alone they are 63/104 and 174/533.
The other 22 pairs have zero gap. These are exact finite-model comparisons,
with no native response or held-out outcome evaluation.

The root-EV oracle independently computes terminal chip payouts from compatible
hand ranks and checks every endpoint at every size. The derived
[CSV](results/factorial-development-shared-size-response-v1.csv),
[Markdown](results/factorial-development-shared-size-response-v1.md) and
[SVG](results/factorial-development-shared-size-response-v1.svg) use the JSON
as their common source. They describe this sensitivity analysis only.

```sh
R=research/strategy_generalization
python3 "$R/factorial_shared_size_response.py" \
  --fixture "$R/fixtures/prospective-economic-factorial-v21-physical-generation-6.json" \
  --bounds "$R/results/factorial-development-economic-bounds-v1.json" \
  --output /tmp/factorial-shared-size-response.json
python3 -m unittest discover -s tests -p test_factorial_shared_size_response.py
python3 "$R/factorial_response_reports.py" \
  --input "$R/results/factorial-development-shared-size-response-v1.json" \
  --prefix /tmp/factorial-shared-size-formats
```
