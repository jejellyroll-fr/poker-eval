# Reach-weighted strategic constraints (#531)

`constrained_equilibrium.py` is a pure-Python offline adapter for bounded
finite games with aggregate per-hand action-probability constraints. It uses
exact rational reach enumeration and a sequence-form two-phase simplex oracle.

- `constraint_campaign.schema.json`: versioned campaign contract.
- `fixtures/six_seat_nlhe_participation_v1.json`: synthetic six-seat Hold'em
  preflop participation fixture with a 40% minimum VPIP constraint.

The adapter reports reach-weighted event probabilities, constraint residuals,
separate original utility, an unconstrained BR upper bound and explicit scope
limits. It does not infer hand-level strategies from aggregate frequencies and
does not claim a two-player Nash equilibrium.

See `docs/cfr/guides/strategic_constraints.md` and
`tests/test_strategic_constraints.py`.
