# Frozen hybrid rule support

The [support report](results/hybrid-rule-support-v1.json) explains the zero
changes observed in the [semantic transfer pilot](hybrid_semantic_transfer.md).
The selected rule requires the same ordered action signature, made-hand
category 5, and a call-to-fold transition.

| First failing predicate | Training cells | Held-out cells |
| --- | ---: | ---: |
| Action signature | 36 | 36 |
| Category | 3 | 4 |
| From or to action | 0 | 0 |
| Changed | 1 | 0 |

The four held-out cells with the matching action signature all fail the
category condition. Counts are unweighted decision cells, with each cell
assigned to its first failing predicate. They do not measure reach or EV.
The held-out rule remains frozen. These counts provide no evidence that a
broader rule would improve EV.

```sh
python3 research/strategy_generalization/hybrid_rule_support.py --output /tmp/rule-support.json
python3 -m unittest discover -s tests/game_theory -p test_hybrid_rule_support.py
```
