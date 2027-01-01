# Adaptive precision policy prototype

Issue #355, CPU storage prototype. The solver-domain API in
`pe_adaptive_precision.h` evaluates one infoset/value-array block laid out as
`[action][combo]`. The RAM storage adapter compares scaled int16 and F32
encodings against F64, stores each block in its selected representation, and
commits the policy state only after encoding succeeds. The execution
configuration carries an explicit positive `precision_error_budget`; the
default remains F64. Storage ports advertise supported precision modes, and
the solver refuses adaptive mode when an injected adapter does not advertise
and implement configured creation.

For a proposed encoding at update `t`, let `e_t` be the maximum absolute
per-value difference between the input block and its decoded representation,
plus a conservative floating-point allowance. The tracked storage bound is
`E_t = E_(t-1) + e_t`, rounded upward. This is a block-local L-infinity bound,
not an exploitability or equilibrium certificate. If each action value has
error at most `E_t`, the difference between two action values has error at most
`2 E_t`; the policy therefore keeps a reduced tier only when every combo's
best action is separated from its runner-up by more than that amount. Exact
ties and ambiguous orderings stay at F64.

Demotion uses a configurable hysteresis fraction of the block's fixed error
budget. Promotion is monotone with respect to the tracked bound: moving to F64
does not erase historical error. The plan/commit split lets a storage adapter
avoid advancing the policy state when persistence fails. Each plan carries its
source block version, so repeated or stale commits are rejected.

The tracked bound covers the storage encoding contribution for one block.
GPU use is rejected. Adaptive v5 checkpoints preserve the controller state
and decoded values when the storage adapter supports snapshots and restore.
The native checkpoint test checks continuation and corruption handling.
The local regret analysis below has additional assumptions. Held-out solve
comparisons and matched-resource improvements remain open production gates.
No performance or equilibrium-quality claim is made.

## Independent native encoding oracle

The focused test compiles the domain controller with a C compiler and checks
its selected encoding against an independent reconstruction. Exact rational
differences of the binary values must fit the declared local bound. The test
also checks cumulative bounds, action ordering, tier transitions, stale commits,
non-finite inputs, extreme scales and intentionally understated bounds.

```sh
python3 -m unittest research.pac_cfr.test_native_precision_oracle -v
```

This checks the domain policy under the host's ordinary floating-point
arithmetic. It does not certify traversal error, storage adapter encoding,
or full-game exploitability.

## Local regret bound for vanilla regret matching

Consider one information set with a fixed action set and unweighted updates.
Let `v_t` be its true counterfactual action values and `w_t` the estimates,
with `max_a |v_t(a) - w_t(a)| <= epsilon_t`. Use the same policy `p_t` for
both values. The difference between the true and estimated regret increments
is at most `2 epsilon_t` in each coordinate, by the triangle inequality and
the fact that `p_t` is a probability distribution.

Let `R_t` be the cumulative estimated regret, `d_t(a) = w_t(a) - p_t·w_t`,
and choose `p_t` proportional to the positive part of `R_(t-1)`, using a
uniform policy when that part is zero. Then `R_(t-1)^+ · d_t = 0`.
The coordinate inequality `((x+y)^+)^2 <= (x^+)^2 + 2 x^+ y + y^2` gives
`||R_T^+||_2^2 <= sum_t ||d_t||_2^2` from zero initial regret. Thus the
positive part of the largest true cumulative regret is bounded by
`sqrt(sum_t ||d_t||_2^2) + 2 sum_t epsilon_t`.

This assumes exact regret matching and valid per-step action-value error
bounds in the same counterfactual units. A storage-block bound alone does not
establish those bounds after traversal. Discounting, clipping, approximate
policy reconstruction and weighted averaging require separate analyses.
No global exploitability claim follows from this local calculation.

`research/pac_cfr/local_regret_bound.py` audits the inequalities with rational
arithmetic on finite traces. Run `python3 research/pac_cfr/test_local_regret_bound.py`
for exact, adversarial and understated-error fixtures.

## Including cumulative-regret storage error

Suppose the stored vector satisfies `R_t = R_(t-1) + d_t + e_t`, where
`d_t(a) = w_t(a) - p_t·w_t` and `||e_t||_2 <= rho_t`. The policy is exact
regret matching on the previous stored vector, starting at zero. The same
orthogonality argument gives
`||(R_(t-1) + d_t)^+||_2 <= sqrt(||R_(t-1)^+||_2^2 + ||d_t||_2^2)`.
The positive-part map is nonexpansive in L2, so induction gives
`||R_T^+||_2 <= sqrt(sum_t ||d_t||_2^2) + sum_t rho_t`.
The induction uses `sqrt((sqrt(B) + S)^2 + D) <= sqrt(B + D) + S` for
nonnegative `B`, `S` and `D`.

The true cumulative regret differs from `R_T` by at most
`sum_t (2 epsilon_t + ||e_t||_infinity)` in each coordinate. Consequently
its largest positive coordinate is bounded by
`sqrt(sum_t ||d_t||_2^2) + sum_t (rho_t + ||e_t||_infinity + 2 epsilon_t)`.
If only `rho_t` is known, replace `||e_t||_infinity` by `rho_t`.

The reference audit accepts the actual stored vectors and rational L2 bounds,
and rejects any step that exceeds its declared budget. It uses exact rational
arithmetic and squared comparisons. It does not infer a storage bound from a
bit width or certify that a production traversal meets the assumptions.
Clipping, discounting, approximate policy reconstruction and weighted updates
remain outside this bound.

## From local to global regret in vanilla CFR

For a finite perfect-recall game, use true counterfactual action values with
chance and opponent reach included, and exact regret matching on the stored
local regrets. The standard CFR decomposition bounds a player's cumulative
external regret by the sum of the positive maximum cumulative counterfactual
regrets over that player's information sets. Apply the local storage and
feedback bound above to each term. Do not sum values computed under different
reach conventions or treat a sampled estimate as a deterministic bound.

For two-player zero-sum games, with unweighted iterations and own-reach
averaging of realization plans, NashConv of the average strategy is the sum
of the players' external regrets divided by the number of iterations. Thus
the sum of the local upper bounds divided by that number bounds NashConv.
This statement assumes exact traversal of the declared game and valid local
error bounds throughout. It does not cover discounted CFR, pruning, weighted
averaging or imperfect recall.

Run the finite Kuhn audit from the repository root.

```sh
python3 -m research.pac_cfr.kuhn_regret_certificate --rounds 20
python3 -m unittest research.pac_cfr.test_kuhn_regret_certificate
```

The audit perturbs counterfactual feedback and rounds stored regrets, then
checks each player's bound against independently enumerated pure responses.
The reported bound can be loose. It provides no production PLO certificate.
