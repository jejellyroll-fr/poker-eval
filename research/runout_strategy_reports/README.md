# Offline reach reports

Run the synthetic example from the repository root with

```sh
python3 -m research.runout_strategy_reports research/runout_strategy_reports/example.json
python3 -m unittest discover -s tests -p test_runout_strategy_reports.py -v
```

The input schema is `pe-reach-input/v1` and the output schema is
`pe-reach-report/v1`. The example compares two independent flop jobs with
weights 1 and 3. Their 20% and 80% bet frequencies yield 65%. Each row retains
its tree and policy generation. The caller must supply the same game, tree
family, ordered action prefix, actor, street, legal action IDs, utility units
and averaging convention for comparable decisions.

For `next_card`, provide `board`, `dead`, a child decision template whose
`board` is the parent board, and rows keyed by integer next card. Turn and river
order is preserved. The default chance distribution is uniform given the
declared dead cards. Supply `chance_weights` for a nonuniform conditional
distribution, including every legal card and summing to one. For `flop_jobs`,
provide targets keyed by job ID with a flop and nonnegative target weight.
Identical retries are counted once and conflicting retries are refused.

`reach` is conditional on the board and excludes the chance or target weight.
The report multiplies them once and normalizes frequencies by total exposure.
Missing policies, reach, mismatched identities and missing jobs are recorded
separately. Missing EVs produce a null aggregate when they have positive
exposure. Textures and quality flags come from the caller. No suit reduction is
performed. A report remains descriptive even with complete target coverage.

This offline interface does not yet import solver or batch manifests directly.
It does not infer reach, reconstruct missing policies or certify a root solve.
