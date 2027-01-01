# PLO4 river observation mapping

Run `python3 -m research.population_calibration.plo4_observation_mapping`
from the repository root. The default synthetic producer is pinned by
SHA-256 in the adapter. The report binds the target identities separately.
Run `python3 -m unittest tests.test_plo4_observation_mapping` for the
round-trip and refusal tests.

The supported decision is HU PLO4-high, OOP facing an IP pot bet after
flop and turn check through and an OOP river check. The context includes
table size, seats in hand, stack, rake, pot, ordered board, texture,
history, and legal action sizes. Size units are chips added in BB.
Each observation retains decision opportunities, exact-bet exposure,
response counts, source window and source cluster interval.

Only exact context matches with complete denominators enter calibration.
Overlapping windows for the same source and context are refused in both
directions. Missing economics, suppressed actions, coarse sizes and
incompatible contexts remain visible with a refusal reason.

The existing v1 calibration format cannot represent ordered boards or
textures. The adapter emits one validated v1 dataset per eligible row
and retains the full context in the mapping report. Never concatenate
these datasets by their v1 context hash. The source cluster interval is
preserved separately from the calibrator's marginal Wilson interval and
Dirichlet-smoothed estimate. None identifies a hand-conditional policy.

For each eligible `calibration_v1` object, pass
`validate_observations.normalized_input(dataset)` to the existing
`pe-population-calibrate` CLI through a separate TSV file. The adapter
does not export locks or infer private cards. Paired root impact and
held-out model scoring require separately supplied candidate policies.

## FPDB synthetic export

The separate audit reads the synthetic example from
[FPDB PR #1696](https://github.com/jejellyroll-fr/fpdb-3/pull/1696), merged at
`f3d8c5605764d1de4c6e29de1b78f742a3ad4df3`. The original file and
SHA-256 sidecar are pinned under `fixtures/fpdb_1694`. The audit verifies
both the file digest and each population's canonical manifest digest.

```sh
python3 -m research.population_calibration.fpdb_observation_audit
python3 -m unittest discover -s tests -p test_fpdb_plo4_observation_audit.py -v
```

The example has two postflop players at a six-seat table. It supplies
texture groups, depth bands and aggregate pot exposure. It lacks ordered
boards, rake, exact effective stacks and pot sizes, and per-decision raise
rights. The audit preserves each group and its source intervals, separates
R1 from river leads in R2, and records the reasons each row cannot map to
the exact decision contract. It emits no calibration dataset or policy.
The source window is unspecified and remains so.

For R1, H and U both have 400 folds in 500 decisions. Their texture rates
are 40%/90% and 80%/80%. At equal texture exposure they yield 65% and 80%.
This comparison uses synthetic weights and provides no hand-level policy.
