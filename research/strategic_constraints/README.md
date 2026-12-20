# Reach-weighted strategic constraints (#531)

`constrained_equilibrium.py` is a pure-Python offline adapter for bounded
finite games with aggregate per-hand action-probability constraints. It uses
exact rational reach enumeration and a sequence-form two-phase simplex oracle.

- `constraint_campaign.schema.json`: versioned campaign contract, including
  optional `analysis.action_descriptors` for non-canonical action IDs.
- `fixtures/six_seat_nlhe_participation_v1.json`: synthetic six-seat Hold'em
  preflop participation fixture with a 40% minimum VPIP constraint.
- `nlhe_river_example.py`: expands the bounded river source manifest with real
  cards and weighted ranges into a campaign, using exact deal probabilities and
  exact seven-card Hold'em showdown evaluation.
- `fixtures/heads_up_nlhe_river_card_range_v1.source.json` and
  `fixtures/heads_up_nlhe_river_card_range_v1.json`: real-card/range heads-up
  river example and its generated campaign fixture. Hero can check for showdown
  or bet half the pot; a 60% minimum bet-frequency constraint binds.
- `solver_bridge.py`: solver v3 callback port (`pe_vector_game_t` /
  `pypokereval.solver_v3_*`), freeze-lock export for the existing lock
  contract (`PE_INFOSET_LOCKED`, `PE_VALUES_LOCKED`,
  `cfr_storage_set_locked_strategy`), and contract attachment for reports.
- `analysis_contract.py`: #455 analysis contract rows
  (`pe-strategy-analysis-row/v1`), complete context identities, and
  eligibility classification (`pe-strategy-analysis-eligibility/v1`).

The adapter reports reach-weighted event probabilities, constraint residuals,
separate original utility, an unconstrained BR upper bound and explicit scope
limits. It does not infer hand-level strategies from aggregate frequencies and
does not claim a two-player Nash equilibrium.

Solver v3 integration is a callback port over the declared campaign tree:
forced posts are deterministic chance nodes and never optimizer infosets.
Fixed locks export as frozen complete distributions; periodic relock
(#147/#148) is explicitly unsupported for aggregate constraints. #455 rows are
emitted per optimizer decision-node occurrence, with one context identity per
row, `hand_mapping: "abstraction_key"`, exact finite-tree realization reach,
and no conditional action EV.

Build the generated campaign fixture from its card/range source with:

```bash
python3 research/strategic_constraints/nlhe_river_example.py \
  research/strategic_constraints/fixtures/heads_up_nlhe_river_card_range_v1.source.json \
  --output research/strategic_constraints/fixtures/heads_up_nlhe_river_card_range_v1.json
```

The optional campaign block `board_cards` carries the five river cards into
reports and the #455 context (`street_id: 3`, `board_card_count: 5` and the
canonical `board_mask`). The #455 hand mapping remains `abstraction_key`; the
example does not claim concrete-combo EV or full-tree navigation.

See `docs/cfr/guides/strategic_constraints.md`,
`tests/test_strategic_constraints.py`,
`tests/test_strategic_constraints_bridge.py`,
`tests/test_strategic_constraints_nlhe_example.py` and
`tests/test_python_strategic_constraints.py`.
