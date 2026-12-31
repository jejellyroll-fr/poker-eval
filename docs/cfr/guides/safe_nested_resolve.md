# CFR subgame resolution and validation

The existing `pe_cfr_resolve_subgame` provides a two-player gadget and an
optional trunk lock. The trunk-only method is useful for local experiments.
Its result has no general whole-game safety guarantee. The multiway fallback
also has no two-player safety guarantee.

The gadget follows the terminate/follow construction described by
[Burch, Johanson and Bowling (2014)](https://bowlingmh.github.io/publications/b2hd-14aaai-cfrd.html).
Repeated resolving is discussed by
[Brown and Sandholm (2017)](https://arxiv.org/abs/1705.02955).
The implementation requires a complete information-set boundary, consistent
counterfactual normalization and an appropriate zero-sum game. The caller
must establish these conditions and retain the blueprint outside the
subgame. A reported margin compares profile values and alone does not certify
whole-game exploitability.

## Chance and reach

The blueprint walk now includes normalized chance reach when aggregating
histories belonging to the same information set. The gadget uses the
supplied positive reaches as direct chance weights. Duplicate or nonfinite
boundary entries are rejected. A resolve with no positive boundary reach is
rejected. Zero-reach entries do not participate in the chance fan.

The general scalar CFR traversal has separate chance-reach handling for
regret and averaging that requires further validation for shared information
sets with nonuniform chance. The weighted-boundary test covers the CFV walk
and gadget distribution, not a general convergence guarantee for that case.

## Independent checks

`test_cfr_nested_resolve_oracle` enumerates pure strategies over a small
two-player full game. It compares a blueprint, a deliberately unsafe
replacement, an outer resolve and a nested resolve using whole-game NashConv.
`test_cfr_resolve_weighted_boundary` checks a shared information set with
unequal and zero chance weights and checks rare gadget outcomes.

The tests cover finite synthetic fixtures. A general offline CFR-D
decomposition solver, off-tree action translation, checkpointed nested
solving and bounded NLHE/PLO turn and river certification remain separate
work. Do not infer safety for those cases from these tests.
