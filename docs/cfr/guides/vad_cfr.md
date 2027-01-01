# VAD-CFR reference implementation

VAD-CFR is an experimental CPU F64 preset reproduced from Li et al.,
*Discovering Multiagent Learning Algorithms with Large Language Models*,
arXiv revision **2602.16928v3 (7 May 2026)**, Appendix 7.2.1, Listing 3.
The source paper is licensed under CC BY 4.0. This implementation is an
independent translation of the update rules, not a copy of the paper's code.

## Update semantics

The solver's 1-based iteration `t` corresponds to the paper's 0-based index
`i = t - 1`. For each visited infoset, in traversal order, let
`m = max_a |r_i(a)|`. The persisted EWMA is initialized to zero and updated
as `e_i = m` for `i = 0`, otherwise `e_i = 0.1 m + 0.9 e_(i-1)`. The
normalized volatility is `v = min(1, e_i / 2)`. The discount exponents are
`alpha = max(0.1, 1.5 - 0.5 v)` and `beta = min(alpha, -0.1 - 0.5 v)`;
for `t = i + 1`, each discount is `t^exponent / (t^exponent + 1)`.

For each action, positive instantaneous regret is multiplied by `1.1`.
The old signed regret is discounted by the factor selected from its sign, the
boosted instantaneous regret is added, and the result is floored at `-20`.
The next policy projects the discounted old regret plus optimistic boosted
regret, with optimism
`(1 / (1 + i / 100)) * max(0, 1 - 0.5 v)`. Its positive part is raised to
`1.5` and normalized; an all-zero projection yields a uniform policy.

Average-policy accumulation is suspended for `i < 500` by default. After
warm-up, its per-infoset weight is the product of:

- `(i + 1)^gamma`, where `gamma = min(4, 2 + 1.5 * min(1, m / 2))`;
- the stability factor `1 / (1 + m^1.5)`;
- the regret-magnitude factor `(1 + m / 2)^0.5`.

## Architecture and scope

The equations live in the solver domain. The CPU reference compute adapter
applies them to deterministic update batches; the next policy and EWMA live in
the storage port's `CURRENT` and `ALGORITHM_STATE` arrays. The ordinary checkpoint
format serializes both arrays, and the checkpoint config hash includes the
warm-up setting. The plan rejects non-reference compute/traversal settings.
The reference adapter applies the same domain update independently to every
combo lane in a vector infoset. Regret, policy and average slots retain the
solver's action-major layout, while the volatility EWMA is persisted per combo.

The average-policy-valid flag remains false until the first post-warm-up
contribution. Exact best-response measurements and strategy queries are
withheld before that point, so the empty average is never reported as a
uniform policy or as a convergence measurement.

This reproduces the published reference rules; it does not establish a
convergence theorem or a PLO performance improvement. The paper reports
benchmarks on OpenSpiel games, not this repository's PLO4 spots.
OpenSpiel-compatible Kuhn and Leduc fixtures, held-out 4-player Kuhn curves and
the measured 3-player Leduc resource limit are summarized in
`docs/cfr/research/issue341_five_spot_status.md`.

The two-iteration production API fixture in
`tests/test_pe_solver_api.c::test_pe_solver_api` checks the adaptive regret
discounts, persisted volatility EWMA and policy, and magnitude-weighted
average against the one-step two-action game. It sets warm-up to zero to make
both average contributions observable; the separate default warm-up contract
continues to be checked by the existing API fixture.
