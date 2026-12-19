# Predictive CFR+ and HS-PCFR+

The opt-in `pcfr+` preset implements Predictive Regret Matching+ (PCFR+) on
the portable F64 full-vector CPU reference lane. Its policy follows Farina,
Kroer and Sandholm (AAAI 2021). At infoset `I`, with cumulative clipped
regret `z`, previous instantaneous loss prediction `m`, and the policy
`x_prev` that produced it, the next policy is

```text
theta[a] = max(0, z[a] + sum_b(m[b] * x_prev[b]) - m[a])
x[a]     = theta[a] / sum_b(theta[b])
```

When the positive mass is zero, the policy is uniform. The first iteration
starts with zero regret and prediction, so it is uniform. After each full
vector traversal, the CPU reference adapter stores `max(z + delta, 0)` and
predicts losses as `m = -delta`, because traversal emits utility advantages.
It also persists the policy used for that iteration. The average strategy
uses iteration-squared weights.

The solver uses the paper's alternating-update convention. It walks the full
tree once for each player and applies that player's regret, prediction, policy
and average updates before the next player's traversal. Thus the second pass
observes the first player's updated policy. The preset rejects other
traversals, pruning, precision modes, compute update adapters, and
caller-supplied strategy callbacks instead of silently using a different
algorithm. Prediction and previous-policy arrays are part of the storage
estimate and checkpointed as ordinary versioned solver state.

The `hs-pcfr+-15` and `hs-pcfr+-30` presets implement the 2026 paper's
training-free gamma schedules over the configured horizon `n`:

```text
gamma_15(t) = 15 - 5 * min(t, n) / n
gamma_30(t) = 30 - 5 * min(t, n) / n
```

HS-PCFR+ uses the paper's simultaneous-update convention and applies its
scheduled discount recursively to the running average with weight
`(t / (t + 1))^gamma(t)`, then adds the current strategy contribution. The
preset reports both schedule and horizon in the execution plan. The default
horizon is 1000; HS presets reject a zero horizon.
The base PCFR+ preset remains the distinct alternating-update algorithm with
quadratic `t²` weights.

The two-iteration production API fixture in
`tests/test_pe_solver_api.c::test_pe_solver_api` checks PCFR+'s predicted loss
vector, next policy, clipped cumulative regrets and quadratic average against
a hand-computed two-action game. `tests/test_predictive_kuhn_oracle.c` adds
independent game-level Kuhn comparisons of regret, prediction, policy and
average vectors for PCFR+ and both HS-PCFR+ schedules at horizons 1–4. Leduc
coverage is provided by `tests/game_theory/test_leduc_openspiel.c`: a separate
scalar tree walk compares every stored PCFR+ regret, prediction, policy and
average vector through iteration four on the two-round Leduc tree. Its
predictive adapter uses seat-specific infosets; it does not inherit the legacy
fixture's cross-seat information-set abstraction. Synthetic-infoset scalar
trajectories are checked by `tests/test_pcfr_plus.c`. Checkpoint/restart
round-trips for PCFR+ and HS-PCFR+(15/30), including every persisted value
array, are checked by `tests/test_pe_checkpoint_v2.c`. The matched PLO4
campaigns and their declared sampled-game scope are summarized below and in
`benchmarks/solver/README.md`. These checks do not establish a broader
performance or convergence claim.

The same API fixture checks both HS-PCFR+ schedules at horizon two. The
assertions pin the shared predictive regret trajectory and each schedule's
independently calculated recursive average weight.

## PDCFR+

The opt-in `pdcfr+` preset implements the weighted predictive update from Xu et
al. (IJCAI 2024) in the same CPU F64 full-vector boundary. With clipped
cumulative regret `R`, instantaneous regret `r`, predicted regret `v`, and
iteration `t`, the regret and next-policy rules are:

```text
R_t       = max(0, R_(t-1) * (t-1)^alpha / ((t-1)^alpha + 1) + r_t)
v_(t+1)  = <r_t, x_t> - r_t
x_(t+1)  = normalize(max(0, R_t * t^alpha / (t^alpha + 1) + v_(t+1)))
X_t       = X_(t-1) * ((t-1) / t)^gamma + x_t
```

The default exponents are `alpha=2.3` and `gamma=5`, matching the paper's
PDCFR+ experiments and the authors' reference implementation. Both are
configurable and shown in the execution plan. The paper's convergence bound
assumes a two-player zero-sum imperfect-information game, both players use
weighted regret minimizers with the same average-strategy weights, and the
ratio `tau_t / w_t` stays positive and non-increasing. The paper reports
`alpha=2.3, gamma=5` as empirically selected parameters, while explicitly
noting that this practical setting need not satisfy the theorem's weighting
condition. Therefore this preset and the PLO experiments do not claim that
the bound certifies convergence for the default parameters. See the
[IJCAI 2024 paper](https://www.ijcai.org/proceedings/2024/583) and the
[authors' reference implementation](https://github.com/rpSebastian/PDCFRPlus).
The solver uses alternating player updates as in the reported experiments.
Previous instantaneous regret and policy are included in the memory estimate
and checkpoint compatibility hash. PDCFR+ currently requires a two-player
full-vector solve, no callback-supplied strategy or pruning, F64, and the
`cpu_ref` traversal/update adapters; unsupported combinations fail planning.

The two-iteration production API fixture in
`tests/test_pe_solver_api.c::test_pe_solver_api` checks PDCFR+'s discounted
regrets, predicted loss, policy and recursive average against a hand-computed
two-action game. `tests/test_predictive_kuhn_oracle.c` independently compares
the game-level Kuhn regret, prediction, policy and average trajectories at
horizons 1–4. `tests/game_theory/test_leduc_openspiel.c` also compares a
separate scalar PDCFR+ trajectory against the production solver through
iteration four, including discounted regret, prediction, previous policy and
the discounted average. PLO4 river comparisons against CFR+, fixed DCFR,
HS-DCFR, PCFR+ and HS-PCFR+, plus the 512-combo turn extension, are published
in `docs/cfr/research/predictive_cfr_5spot.md` and the linked JSON artifacts.
These are bounded sampled-game results and make no broader PLO performance
claim.

## WOP-CFR

The opt-in `wop-cfr` preset reproduces the distilled WOP-CFR update from Li et
al. (arXiv:2602.16928) in the CPU F64 full-vector lane. At iteration `t` (one
based), the old regret discount is `t^1.5/(t^1.5+1)` for a non-negative
regret and `t^-0.1/(t^-0.1+1)` for a negative regret. The policy for the next
iteration is formed from that same discounted old regret plus
`r_t/(1+(t-1)/100)`, clipped at zero, raised to `1.5`, and normalized. The
average strategy skips the first 500 iterations, then adds `t²` times the
current reach-weighted policy. The warm-up horizon is configurable, defaults
to 500, appears in the execution plan and participates in checkpoint
compatibility.

This preset keeps signed cumulative regrets and stores the current projected
policy in the generic `PE_VALUES_CURRENT` storage slot. It rejects unsupported
traversal, pruning, precision, compute adapters and callback-supplied
strategies during planning/runtime. A two-iteration production API fixture now
checks signed regret discounting, the persisted policy and quadratic average
with warm-up explicitly set to zero. Independent Kuhn/Leduc checks, held-out
4-player Kuhn curves with CFR, CFR+, LCFR and DCFR baselines, and the measured
3-player Leduc validation and resource limits for issue #341 are recorded in
`docs/cfr/research/issue341_five_spot_status.md` and its JSON artifacts.
PCFR+ and HS-PCFR+ remain two-player-only in this repository and are rejected
explicitly for multiway games.
