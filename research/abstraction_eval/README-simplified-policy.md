# Simplified policy validation

Run the bounded PLO river experiment from the repository root with NumPy and SciPy.

```sh
OPENBLAS_NUM_THREADS=1 python3 -m research.abstraction_eval.simplified_policy --cards 4
OPENBLAS_NUM_THREADS=1 python3 -m unittest research.abstraction_eval.test_simplified_policy
```

The baseline is the identity-policy LP solution on the same weighted river
fixture used by the original-game lift experiment. The example rules are
illustrative, and are not trained or certified as a good simplification. Each
rule specifies a node, inclusive `min` and `max` strength levels and the
probability of the node's second action. Strength levels are ordinal ranks
among distinct hand strengths in that seat's fixture, scaled to [0, 1]. Equal
strengths share a level. The second actions are bet at `open0` and `after1`,
and call at `facing0` and `facing1`.

Pass a JSON array with `--rules path.json` to use other rules. Overlapping
matches and uncovered rows fail by default. `--overlap first` selects the
first matching rule in input order. `--fallback baseline` fills uncovered
rows from the baseline, and the report counts both overlaps and fallbacks.
All original rows are included, even when unreachable under the policy.

The report includes the original game specification and its hash, both
policies, frozen-opponent value, and exhaustive original-game unilateral
deviation gains. Local action EVs condition on reaching each row under that
policy and freeze all other decisions. Unreachable rows have no conditional
EV or local loss. Reach-weighted local losses can overlap across decisions
and are not a global exploitability certificate. The finite single-bet river
results do not certify full-range or earlier-street play.
