# Bounded future-game evaluation

## Satellite qualification utility

`pe_future_evaluate_qualification` reports the probability of earning one of
the declared number of identical seats. Its policy variant accepts the same
deterministic state-dependent winner callback as the monetary evaluator.
The input prize fields are ignored. Bounty mode, cash fraction and all bounty
balances must be zero. The result uses `prize_ev` and `total_ev` for
qualification probabilities, and zero for `bounty_ev`.

Simulation stops once the number of active players is at most the number of
seats. Simultaneous eliminations split the remaining places equally. If the
horizon ends before qualification, flat-payout ICM supplies the terminal
probabilities. The result is exact for the declared finite policy and terminal
model in enumeration mode. Sampling reports the standard error of the
estimated probability. It does not model different seat values or play after
qualification.

```sh
tools/pe-fgs-future --stacks 10,20,30 --policy stack --hands 2 \
  --small-blinds 5,10 --big-blinds 10,20 --qualification-seats 2
```

`pe_future_evaluate` evaluates a declared synthetic future policy for two to six
initially active players over zero to eight hands. The input is immutable and
the output is written only on success. Stacks and blind schedules are in chips.
Prizes and bounty balances must use the same currency. Prize EV, cash bounty EV
and their sum are reported separately for each seat.

## Policy and settlement

### Fold or match decisions

`pe_future_evaluate_decisions` accepts a deterministic callback that supplies
relative joint weights for each nonempty participant mask and winner seat.
The callback sees the current stacks, bounties, button and blind schedule.
It can express correlated participation and showdown outcomes. Only active
participants can win, and a player whose forced payment exhausts their stack
cannot fold. Invalid or empty distributions fail without changing the result.
The weights are normalized across all supplied outcomes.

The button rotates among active seats. Heads-up, the button posts the small
blind; with three or more players the next two active seats post the small
and big blinds. Every player posts the ante. Participants match the big blind
plus ante, capped at the smallest active stack. Folded players pay their
positional blind and ante, capped at that same stake. The winner receives all
contributions. This is a bounded fold-or-match model with a common cap. It
does not model raises, ties, separate side pots or action order within a hand.
It supports no bounty, fixed bounty and progressive bounty utility. Exact and
sampled evaluations use the same transitions and node limits as the matched
policy. The existing mystery and qualification APIs do not accept this policy.

The CLI example uses independent fold probabilities by absolute seat,
conditioned on at least one participant. Forced all-in seats participate.
Showdown weights are relative to the button and normalized among participants.
The CLI rejects an empty conditional distribution.

```sh
tools/pe-fgs-future --policy fold --stacks 12,20,35 --payouts 60,30,10 \
  --weights 3,2,1 --fold-probabilities 0.25,0.5,0.3333333333 \
  --hands 2 --small-blinds 3,5 --big-blinds 6,10 --antes 1,2 --button 1
```

### Matched-blind policy

Each hand every active player contributes the big blind plus ante, capped at
the smallest active stack. One winner receives the pot. The caller supplies
positive winner weights in clockwise order from the button, and probabilities
are proportional to those weights. After each hand the button advances to the
next active seat. The small blind is validated as part of the schedule but
does not affect this matched-contribution policy. There are no folds, raises,
side pots or ties in the future policy. For actual settled hands with side
pots or ties, supply the tournament's knockout attribution to
`pe_bounty_apply` as described in [bounty transitions](bounty-transitions.md).

Players eliminated together split the prize places occupied by that group
equally. Fixed bounties pay the full victim balance immediately. Progressive
bounties pay the specified cash fraction and transfer the remainder to the
winner's balance. Remaining bounty balances have no terminal value. This policy
does not model self-bounties or mystery draws. Conditional mystery reward
moments can be computed separately with `pe_bounty_mystery_moments` when the
caller supplies the eligible distribution.

For cash-only mystery rewards, use `pe_future_evaluate_mystery` with
`bounty_mode=0` and zero bounty balances. Supply a distribution for each
reachable elimination, keyed by `pe_future_mystery_event` using the hand
index, active-seat mask before the hand, winner and victim. The recipient
and eligibility mask must identify that winner. Simultaneous eliminations
each use their own distribution. Missing or duplicate events fail evaluation
when required. The table is read only during the call.

In sampled mode, both the per-victim and joint APIs first traverse all
positive-probability paths to validate event coverage. This traversal has its
own `max_nodes` limit, separate from the sampled path budget. An incomplete
table or an exhausted validation budget fails the evaluation even if the
missing event would not have appeared in the samples. State-dependent policy
callbacks must be deterministic across validation and sampling.

The evaluator adds each conditional mean to the winner's cash EV. Rewards
have no effect on future stacks or policy. Monte Carlo standard errors cover
sampled policy paths and exclude mystery-reward variance. This per-victim
interface assumes independent reward draws.

For marginal uncertainty including cash draws, call
`pe_future_evaluate_mystery_moments` with the same inputs. Its `result` matches
the existing API. For each seat, `path_variance` measures variation in the
conditional expected total payoff across policy paths. `reward_variance` is
the expected conditional variance of the draws along those paths. Their sum
is `total_variance`. In exact mode these are population moments and standard
errors are zero. In sampled mode the path variance uses the sample variance,
the reward variance averages the conditional variances, and
`total_standard_error` is the square root of total variance divided by the
sample count. The original `result.standard_error` remains path-only.

Draws are assumed independent conditional on the policy path, including
simultaneous knockouts. The reported standard error describes an estimator
that samples both paths and rewards. The evaluator itself integrates rewards
analytically, so its path-only error describes the estimator it actually
computes. Finite reward pools and cross-seat covariance are not represented.

## Joint simultaneous mystery rewards

Use `pe_future_evaluate_joint_mystery_moments` when rewards for simultaneous
knockouts can be correlated. Each row identifies the hand, active-seat mask,
winner and eliminated-seat mask. Its outcomes describe the total cash reward
to that winner for the whole event. For example, two knockouts that each pay
either 0 or 20 together can be represented by total outcomes `(0, 0.5)` and
`(40, 0.5)`. If they always offset, the total is 20 with probability one.
The two cases have the same mean and different variances.

The policy variant accepts the same deterministic callback as
`pe_future_evaluate_policy`. Both APIs require zero bounty balances and
`bounty_mode=0`. They reject duplicate, invalid or missing reachable events.
The result separates prize EV, bounty EV, path variance and reward variance.
Different hands remain independent conditional on the policy path. Finite
reward pools and reward-dependent future decisions are outside this model.
The existing per-victim API retains its independent-draw semantics.

## Finite mystery reward pools

`pe_future_evaluate_mystery_pool_moments` takes an array of equally likely
cash tickets. Each eliminated player consumes one ticket without replacement,
and the hand winner receives all tickets drawn for that hand. The policy
variant accepts the same deterministic callback as `pe_future_evaluate_policy`.
Cash rewards do not affect future policy or stacks. Use zero bounty balances
and `bounty_mode=0`. A pool may contain 1 to 4096 tickets. Evaluation fails
if any reachable path needs more tickets than the pool contains.

The evaluator integrates the pool analytically. Given a policy path on which
a seat receives `k` of `N` tickets, its conditional reward mean is `k` times
the pool mean. Its conditional variance is the population variance of a ticket
times `k * (N - k) / (N - 1)`, or zero for a one-ticket pool. This accounts
for depletion across hands as well as simultaneous eliminations. The reported
moments are marginal per seat. Monte Carlo samples policy paths, with the same
coverage and budget checks as the other mystery APIs.

For portfolio or table-level uncertainty, use
`pe_future_evaluate_mystery_pool_covariance` or its `_policy` variant with
the same inputs. The result includes the marginal moments and three symmetric
matrices for path, conditional reward and total utility covariance. Their
diagonals agree with the corresponding marginal variances. Off-diagonal
reward covariance accounts for competition for the same tickets. Given seat
counts `k_i` and `k_j` in a pool of `N > 1` tickets, it is
`-population_variance * k_i * k_j / (N - 1)` for distinct seats. A pool of
one ticket has zero conditional covariance. Total covariance adds path and
expected conditional reward covariance. In sampled mode, path covariance
uses the unbiased sample estimator and conditional covariance is averaged
over sampled paths. Rewards remain independent of future decisions.

The offline CLI also exposes the matrices. For example,

```sh
pe-fgs-future --stacks 10,10,10 --payouts 60,30,10 --weights 1,1,1 \
  --hands 1 --big-blinds 10 --small-blinds 5 --pool-tickets 0,20,40
```

The JSON includes `reward_model`, per-player moments and the three covariance
matrices in seat order. `--samples`, `--seed` and `--max-nodes` retain their
usual meanings. Pool tickets cannot be combined with joint event rewards or
fixed/progressive bounty balances.

The `test_fgs_future` target includes a three-seat hand-computed joint fixture
and a seeded Monte Carlo comparison. Run it with
`ctest --test-dir build -R '^test_fgs_future$' --output-on-failure`.

For a CLI example, supply a total-reward distribution shared by every event.
Use the C API for event-specific distributions.

```sh
tools/pe-fgs-future --stacks 10,10,10 --payouts 60,30,10 --weights 1,1,1 \
  --hands 1 --big-blinds 10 --small-blinds 5 \
  --joint-rewards 0,40 --joint-probabilities 0.5,0.5
```

At the horizon, remaining stacks are valued with static ICM. A zero horizon
therefore returns static ICM and zero bounty EV. Equal payouts for qualifying
places represent satellite qualification value in the same currency units.
The model does not infer a seat's eligibility or the value of a ticket. It
does not solve for equilibrium or model discretionary future decisions.

## Independent multiway oracle

The `future_game_oracle` CTest enumerates policy paths and ICM finish orders
using rational arithmetic in Python. It compares prize and bounty EV separately
with the native exact evaluator, then checks seeded Monte Carlo against the
same reference. The three-seat fixtures cover zero through three hands,
rotating relative weights, stack weights, fixed and progressive bounties,
and simultaneous eliminations. The oracle validates the declared matched-blind
policy only. The five-standard-error check is a diagnostic for the fixed seed.

```sh
cmake --build build --target pe-fgs-future
ctest --test-dir build -R '^future_game_oracle$' --output-on-failure
```

## Horizon sensitivity

The [pinned scenarios](../../research/future_game/horizon_fixtures.json)
cover a fixed bounty heads-up game, a three-player progressive bounty game
and a satellite payout with a stack-weighted policy. The runner evaluates
each prefix of the declared blind schedule, including the zero-hand baseline.
It reports per-seat prize, bounty and total EV, changes from both the baseline
and the previous horizon, and seeded Monte Carlo comparisons with exact
finite-policy values.

```sh
cmake --build build --target pe-fgs-future
python3 -m research.future_game.horizon_sensitivity \
  --binary build/tools/pe-fgs-future --samples 20000 --seeds 123,456,789 \
  --max-nodes 1000000 --output /tmp/future-horizons.json
PE_FUTURE_BINARY=build/tools/pe-fgs-future \
  python3 -m unittest discover -s tests -p test_future_game_horizons.py
```

The [recorded arm64 report](../../research/future_game/horizon_results_macos_arm64.json)
contains 120 per-seat comparisons within five reported standard errors.
The report pins the binary, fixture and runner hashes. The five-standard-error
check is a diagnostic for these seeded runs, and does not establish a
simultaneous confidence guarantee. Exact values apply to the specified
matched-blind policy. Node-budget failures stop the run without silently
substituting a shorter horizon or sampled result. Output files must be new.

## State-dependent future policies

`pe_future_evaluate_policy` accepts a deterministic winner-weight callback.
It receives a snapshot of the hand index, button, active seats, stacks, bounty
balances and blind schedule. Return nonnegative weights in absolute seat order,
with zero for inactive seats and at least one positive active weight. The
config's `winner_weight` is ignored. The same callback is used by exact and
seeded Monte Carlo evaluation. Invalid weights or callback failure reject the
whole evaluation without changing the result. Callbacks must depend only on
the snapshot and immutable user data for reproducibility.

This changes the winner distribution of the matched-blind policy. It does not
model betting decisions. The policy interface supports fixed and progressive
bounties. For cash-only mystery rewards,
`pe_future_evaluate_mystery_moments_policy` combines the callback with the
conditional distributions and reports path and reward variance separately.
The same event keys and independence assumptions apply.

For example, use weights proportional to the current stacks with

```sh
tools/pe-fgs-future --policy stack --stacks 15,15 --payouts 100,0 \
  --hands 2 --small-blinds 5,10 --big-blinds 10,20
```

The default `--policy relative` uses the supplied `--weights` as before.

## Reproducible runs

After building the `pe-fgs-future` target, run the following commands from the
build directory. The first is a zero-horizon ICM baseline.

```sh
tools/pe-fgs-future --hands 0 --stacks 60,40 --payouts 100,0 --weights 3,1
tools/pe-fgs-future --hands 1 --small-blinds 5 --big-blinds 10 --antes 0 \
  --stacks 10,10 --payouts 100,0 --weights 3,1 \
  --mode progressive --bounties 20,30 --cash-fraction 0.5
tools/pe-fgs-future --hands 1 --small-blinds 5 --big-blinds 10 --antes 0 \
  --stacks 10,10 --payouts 100,0 --weights 3,1 \
  --mode progressive --bounties 20,30 --cash-fraction 0.5 \
  --samples 50000 --seed 123 --max-nodes 100000
```

Without samples, the evaluator enumerates the finite tree exactly. With at
least two samples it uses seeded Monte Carlo and reports the standard error of
total EV. The node limit counts visited states, including terminal states and
repeated samples. Exhausting it fails the evaluation. Compare runs with
different `--hands` values to assess horizon sensitivity. The result is exact
only for the declared finite policy when enumeration is used. It is an
approximation of future tournament play in either mode.

## CFR terminal integration

`pe_cfr_future_context_create` precomputes a future evaluation for each stable
terminal key. Supply one `pe_future_config_t` per key and a node budget per
terminal. All configurations must use the same players in game seat order.
Install the immutable snapshot with `pe_cfr_set_future_utility` and keep it
alive while the game uses it. `pe_cfr_future_lookup` exposes prize EV, bounty
EV, total EV and Monte Carlo standard errors for each key. Missing keys fail
the solve or evaluation. Duplicate keys and exhausted budgets reject creation.

Exact mode uses zero samples. Sampled mode uses the supplied seed separately
for each terminal, giving reproducible estimates and common random numbers.
These fixed estimates can introduce sampling error into the solved game.
For current-hand eliminations, use `pe_cfr_future_context_create_settled`.
Each terminal maps the future evaluator's local seats to game seats and adds
explicitly settled prize and bounty rewards in game-seat order. The caller
must resolve finishing positions and knockout attribution first and avoid
counting rewards twice. With one survivor, supply all awards in the settled
arrays. No equilibrium guarantee is implied for non-zero-sum utilities.

Run `ctest --test-dir build -R '^test_cfr_future_utility$' --output-on-failure`
after building the corresponding test target.

For cash mystery rewards drawn without replacement, use
`pe_cfr_future_context_create_settled_pools` with one ticket pool per terminal.
The future configuration must use zero bounty balances and no fixed or
progressive bounty mode. A terminal with one survivor takes an empty pool.
Pool storage is needed only during creation. `pe_cfr_future_pool_lookup`
returns prize and bounty EV together with path variance, reward variance,
total variance and total standard error in game-seat order. Settled rewards
are deterministic. The standard error in `pe_cfr_future_lookup` still covers
policy paths only. CFR uses the precomputed expected utility and does not
optimize for variance. Future policy and stacks do not depend on cash draws.

## Independent finite-pool verification

The shared-library `future_pool_oracle` CTest enumerates physical ticket
permutations without replacement and rational winner paths. It compares prize
and bounty EV, path variance, reward variance and total variance separately.
It also checks seeded sampling and rejection of an insufficient pool without
publishing partial results. The cases use the declared matched-blind policy.

```sh
ctest --test-dir build -R '^future_pool_oracle$' --output-on-failure
```

## Independent horizon component checks

The horizon runner v2 enumerates the declared matched-blind paths and ICM
finish orders independently using rational arithmetic. It checks prize and
bounty EV separately against the native exact result at every horizon.
The report includes rational component values and sampled component
differences. The five-standard-error check applies to total EV only.

```sh
python3 -m research.future_game.horizon_sensitivity \
  --binary build/tools/pe-fgs-future --output /tmp/horizons-v2.json
python3 -m unittest tests.test_future_component_oracle
```

The oracle supports two to six players, the stack or relative-weight policy,
and up to eight hands. Its node budget includes ICM enumeration. Unsupported
inputs or an exhausted budget fail the audit. The small model uses the big
blind plus ante as the matched stake and rotates the button past eliminated
seats. It does not model general betting or an equilibrium.
