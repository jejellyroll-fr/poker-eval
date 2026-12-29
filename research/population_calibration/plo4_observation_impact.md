# Paired impact and held-out scoring for synthetic PLO4 observations

Run from the repository root with a built `pe-population-robust` executable.

```sh
python3 -m research.population_calibration.plo4_observation_impact --evaluator /path/to/pe-population-robust
PE_POPULATION_ROBUST=/path/to/pe-population-robust python3 -m unittest tests.test_plo4_observation_impact
```

The pinned producer is validated by the observation mapper. The nominal
80/100 and 320/400 rows and the alternative 40/100 and 360/400 predictions
both average 80% with 20/80 exposure weights. They remain separate ordered
board strata. The two hidden assignments per board have equal reference
weight. Explicit baseline and candidate policies, conditional EV and both
sets of reach weights are supplied by the synthetic fixture.

Each hand is passed to the #558 root-impact adapter. Results are summed
within each model before calculating the weighted nominal and worst paired
delta. This retains the shifted candidate reach and avoids combining
independently worst hands. The fixture yields nominal −2.96 BB and worst
−3 BB. The disjoint synthetic evaluation window scores the declared fold
predictions using Brier and log loss. The 0.20 mix drift exceeds the 0.15
threshold, so the example abstains.

These are synthetic finite-model results. The example does not identify a
private-hand policy from aggregate observations, establish a calibrated
response model, or generalize its economics to a live population. Source
cluster intervals remain separate from marginal calibration uncertainty.
