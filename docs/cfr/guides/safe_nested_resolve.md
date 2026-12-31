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

## Bounded PLO4 river replacement

Run the exact offline control and its independent pure-response tests with

```sh
python3 -m research.cd_cfr.plo4_safe_boundary
python3 -m unittest research.cd_cfr.test_plo4_safe_boundary
```

The fixed single-bet river tree allows only P0's response after check/bet to
change. For each P1 hand, the bound uses the joint private-deal probability
times P0's check probability. P1's own bet probability is excluded from that
counterfactual reach, including when P1 never bets in the blueprint. The LP
maximizes P0's value against the frozen P1 policy while capping each P1 hand's
bet-branch value at its blueprint value. Zero counterfactual mass is skipped.

P1's alternative check and all other policies remain unchanged. Consequently
the bound prevents an increase in P1's whole-game best-response value in this
finite tree. P0's best-response value is unchanged because P1 is fixed.
The test enumerates pure responses independently and checks the full-game
NashConv. A deliberately relaxed boundary can increase that gap. The slack
is a conditional value per P1 hand, multiplied by its counterfactual mass.

This control does not implement a general CFR-D decomposition or a turn solve.
Its guarantee depends on the complete fixed tree, exact weights and values,
and the unchanged policies outside the replaced response.

## Chance and reach

The blueprint walk now includes normalized chance reach when aggregating
histories belonging to the same information set. The gadget uses the
supplied positive reaches as direct chance weights. Duplicate or nonfinite
boundary entries and overflowing boundary totals are rejected. A resolve with no positive boundary reach is
rejected. Zero-reach entries do not participate in the chance fan.

The scalar traversal carries normalized chance reach into regret and average
updates. It freezes the strategy at each information set for the duration
of a chance-containing walk, so shared histories use the same policy.
Zero-weight outcomes are skipped. Weights are scaled before summation to avoid
overflow, and invalid weights fail the solve. The shared-information-set
regression checks two iterations with unequal and large weights in both orders.

## Independent checks

`test_cfr_nested_resolve_oracle` enumerates pure strategies over a small
two-player full game. It compares a blueprint, a deliberately unsafe
replacement, an outer resolve and a nested resolve using whole-game NashConv.
`test_cfr_resolve_weighted_boundary` checks a shared information set with
unequal and zero chance weights and checks rare gadget outcomes.
The `test_cfr_weighted_shared_infoset` regression independently checks
the scalar regret and average masses for a shared information set.

The tests cover finite synthetic fixtures. A general offline CFR-D
decomposition solver, off-tree action translation, checkpointed nested
solving and bounded NLHE/PLO turn and river certification remain separate
work. Do not infer safety for those cases from these tests.
