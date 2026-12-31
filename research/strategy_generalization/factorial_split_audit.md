# Factorial split leakage audit

The audit checks the frozen physical generation 6 fixture without reading
candidate outcomes. It canonicalizes each five-card board under all 24 suit
permutations and verifies its declared family key. It separately canonicalizes
the opponent's weighted range under global suit permutations, normalizing
weights and ignoring row and private-card order. A matching identity across
splits is reported as a conflict. Declared range seeds are checked as well.

The current fixture has 50 contexts per split and no exact cross-split conflicts
under these checks. It is also compared against the pinned historical v2 and
v3 physical fixtures, with no exact board or opponent-range conflicts found.
High/low variants within one split can share identities.
The range comparison deliberately ignores the board to detect repeated
opponent range families across different boards.

This audit does not detect near-duplicate distributions, other historical fixture
overlap, shared checkpoint ancestry or duplicate policy exports. Those checks
remain necessary before prospective execution. It does not evaluate native
responses, candidate EVs or held-out outcomes.

## Reproduce

```sh
python3 research/strategy_generalization/factorial_split_audit.py \\
  --fixture research/strategy_generalization/fixtures/prospective-economic-factorial-v21-physical-generation-6.json \\
  --output /tmp/factorial-split-audit.json
python3 -m unittest discover -s tests -p test_factorial_split_audit.py
```

The command exits nonzero on cross-split conflicts or a changed fixture digest.
