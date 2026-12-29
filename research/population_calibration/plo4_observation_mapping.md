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
