# Multiplayer convergence metrics (issue #234)

This guide formalises the metrics poker-eval uses to describe the quality of a
solved strategy profile, especially for multiplayer (multiway) games where a
single scalar exploitability number is not meaningful. The authoritative
definitions live in `include/poker_eval/solver/pe_solver.h`
(`pe_metrics_t`) and `include/poker_eval/solver/pe_best_response.h`.

## Definitions

For a profile `sigma`, let `BR_i(sigma_-i)` be player `i`'s best response to
the other players' strategies.

| Metric | Definition | Where |
|--------|------------|-------|
| `br_gap[i]` | `u_i(BR_i(sigma_-i), sigma_-i) - u_i(sigma)`, clamped at 0 | `pe_metrics_t::br_gap` |
| `nash_conv` | `sum_i br_gap[i]` — the NashConv of the profile | `pe_metrics_t::nash_conv` |
| `max_br_gap` | `max_i br_gap[i]` — the worst single player | `pe_metrics_t::max_br_gap` |
| `mean_br_gap` | `nash_conv / num_players` | `pe_metrics_t::mean_br_gap` |
| `exploitability_raw` | legacy alias of `nash_conv` (kept for ABI compatibility) | `pe_metrics_t::exploitability_raw` |

`nash_conv` is the total unilateral improvement still available across all
players. The aggregate alone can hide one badly exploitable player — a
3-player profile with gaps `[0.01, 0.01, 5.0]` has the same NashConv as one
with `[1.67, 1.67, 1.68]` — which is why `max_br_gap` and `mean_br_gap` are
always reported alongside it, and why per-player `br_gap` is never collapsed
away for multiplayer measurements.

### Companion diagnostics

Two further caller-supplied diagnostics are carried in the same raw currency:

- `cce_gap` — the deviation gain available under a coarse correlated
  equilibrium (deviations permitted by a correlating device). The built-in
  measurement paths do not compute it yet and report `0.0`; external callers
  who compute it must pass a non-negative value in the same raw currency.
- `utility_imbalance` — a non-negative measure of how unbalanced the realised
  utility vector is (how far the profile's payoffs are from symmetric/balanced
  play). Same convention: `0.0` from the built-in paths, caller-supplied
  otherwise.

## Units and normalisation

Raw metrics (`nash_conv`, `br_gap[i]`, `max_br_gap`, `mean_br_gap`) are in the
game's own currency, per game. The unit is stated explicitly through
`pe_metrics_t::nash_conv_unit` (see `pe_metric_unit_name()`):

| Unit | Name | Conversion |
|------|------|------------|
| chips/game | `chips/game` | raw value |
| bb/game | `bb/game` | `raw / big_blind` |
| mBB/game | `mbb/game` | `raw / big_blind * 1000` |

`big_blind` is the `execution.big_blind` configuration value; it is echoed in
`pe_metrics_t::big_blind`. Pre-normalised variants are provided:
`nash_conv_bb_per_game` and `nash_conv_mbb_per_game`. Every printed output
(CLI stdout, JSON report, Studio) states the unit alongside the value.

## Guarantees: exact vs sampled vs no-regret

A measured value must never be confused with a guarantee. Two fields separate
the concerns:

- `br_mode` (`pe_br_mode_t`) — how the measurement was produced:
  - `PE_BR_EXACT`: deterministic full traversal. The numbers are
    ground truth (up to floating-point round-off).
  - `PE_BR_SAMPLED`: empirical estimate from random trajectories. It deals
    every player's cards at the root and picks the best action per dealt
    history, so the best responder sees the opponents' cards (issue #579).
    That makes it an upper bound that does not converge to the true value:
    on a river-root game it stays 8-230x above the exact NashConv whatever
    the iteration count or `--br-samples`.
  - `PE_BR_AUTO`: resolved to one of the two; the result reports the mode
    actually used.
- `guarantee` (`pe_guarantee_t`) — what the measurement certifies:
  - `PE_GUARANTEE_NASH`: exact measurement of a two-player zero-sum game;
    `nash_conv == 0` certifies a Nash equilibrium.
  - `PE_GUARANTEE_NO_REGRET_ONLY`: exact measurement of a multiway (or
    otherwise non-Nash-certifying) zero-sum game. A zero NashConv certifies a
    coarse-correlated / no-regret outcome, **not** a Nash equilibrium.
  - `PE_GUARANTEE_EMPIRICAL`: the measurement sampled. No equilibrium claim
    is licensed, regardless of how small the value is. A low sampled value
    alone must never be read as an equilibrium guarantee.
  - `PE_GUARANTEE_UNSPECIFIED`: no game topology was available to classify
    the measurement.

## Externally funded dead money (a splash)

A room-funded splash is carried money: it is added to the root pot without
debiting any seat, so it is in no player's invested amount. Every payout path
hands the pot to the live winners, minus each seat's own investment, and the
terminal utilities of a rake-free splash game therefore sum to the splash on
fold-outs and showdowns alike. They do not sum to zero. A test fixture walks
every terminal of a dealt splash game at two, three and six seats in Hold'em,
and at three seats in PLO4, PLO5 and PLO6, and checks that sum, and that the
short three-seat stack never wins a deeper side pot
(`tests/test_preflop_allin_game.c`). The side-pot fixtures in
`tests/test_pe_pots.c` check the award split: a folded seat, an earlier
all-in, and a main pot tied between two winners.

That constant sum does not weaken the metrics above:

- `br_gap[i]` is a difference of two payoffs of the same player, so adding a
  constant to that player's utility changes neither term. `nash_conv`,
  `max_br_gap` and `mean_br_gap` keep their meaning and their unit for a
  constant-sum game.
- A two-player constant-sum game is strategically equivalent to the zero-sum
  game obtained by subtracting the constant, so an exact two-player
  measurement still certifies Nash. `PE_GUARANTEE_NASH` remains valid for
  that case.
- A splash is accepted only at a preflop root, and a root deal is enumerated
  only at a river root, so `--br-mode exact` can never measure a splash root:
  the tool exits non-zero and writes no report
  (`tests/check_pe_preflop_splash_root.cmake`). A splash solve therefore
  always deals by sampling and reports `PE_GUARANTEE_EMPIRICAL`; no splash
  solve claims a Nash certificate. Multiplayer keeps
  `PE_GUARANTEE_NO_REGRET_ONLY` for the same reason as a zero-sum multiplayer
  game.

### Supported splash lanes and limits

- **Classic blinds root.** `pe-preflop-solve --root-dead-money AMOUNT` puts
  the splash on the classic blind root without `--root-posts`. A preflop JSON
  tree can be given too. The splash sweep
  (`benchmarks/solver/splash_sensitivity.py`) checks the exported root and the
  first decision's pot against arithmetic computed outside the solver, and
  refuses a run whose root disagrees with the declared splash.
- **Explicit per-seat roots.** `--root-posts` keeps its rule: one post per
  player, plus `--root-dead-money` and a preflop JSON tree.
- **Generated lane.** Without a tree, the generated fold/all-in preflop lane
  accepts the same `--root-dead-money`.
- **Monker import.** A native preflop `.tree` seats its header's `dead_money`.
  The header's posts, dead money and stacks are scaled by the same factor,
  anchored on the declared `--sb/--bb`. A header whose posts give no big-blind
  anchor, or whose dead money is negative or non-finite, is refused instead of
  falling back to the command-line root
  (`tests/check_pe_preflop_monker_identity.cmake`).
- **Terminal fixtures.** Hold'em at two, three and six seats, and PLO4, PLO5
  and PLO6 at three seats, walk every terminal and check the payout split.

The room contributes before the first decision. The splash enters the root
pot, belongs to no seat, and raises neither a post, the amount to call, the
minimum raise nor the acting order. Every dealt-in seat contests it under
main-pot rules: it stays in the main pot when a seat went all in earlier, and
a folded seat never wins it.

Rake, fees, room-specific eligibility, conditional awards and timing are not
modelled. This lane is rake-free, so terminal utilities sum to the splash and
no certified net EV is claimed. A splash is accepted only at a preflop root;
`--street flop`, `turn` and `river` refuse it, as do negative and non-finite
amounts. `--br-mode exact` refuses a splash root, as described above.

The `game_fingerprint` published in the report, stored in the checkpoint and
written as the EV JSONL `context_identity` covers the root dead money, posts,
pot, stacks, blinds and minimum raise. `--resume` refuses a checkpoint from
another splash amount or one written before the root entered the fingerprint,
and the sweep refuses two splash amounts that publish the same fingerprint.

## Sampling metadata

When `br_mode == PE_BR_SAMPLED`, `pe_metrics_t` also carries:

- `sample_count` — total trajectories drawn by the measurement.
- `seed` — the RNG stream used (a deterministic function of the solve seed
  and the measurement iteration), so a measurement can be replayed.
- `measurement_iteration` — the solve iteration at which the measurement was
  taken. The metrics of a *previous* measurement stay visible until the next
  check runs; this field disambiguates them.
- `standard_error`, `confidence_interval_95` — reserved statistics of
  `nash_conv` in its raw unit. **Zero means "not computed", not "no error".**
  The current sampled best response does not expose per-trajectory payoffs,
  so no honest interval can be derived and both stay `0.0`.

On an exact measurement `sample_count`, `seed` and both statistics are `0`.

## Multiplayer stopping criteria

In addition to the historical `target_exploitability_mbb`, the configuration
accepts:

- `target_nash_conv_mbb` — stop when `nash_conv_mbb_per_game <= target`.
- `target_max_br_gap_mbb` — stop when the worst player's BR gap, in mBB/game,
  is at or below the target.

A stop fires only when **every** enabled (non-zero) target is satisfied by the
same BR measurement. All targets require `execution.big_blind > 0` and
`exploitability_interval > 0`.

Guarantee semantics carry over to stopping: when the measurement is sampled,
reaching a threshold is an **empirical** observation about an estimate, never
a certificate. Only a `PE_BR_EXACT` measurement of a two-player zero-sum game
promotes "target reached" into a guarantee.

## CLI / Studio

- `pe_preflop_solve` accepts `--br-mode sampled|exact|auto` (default
  `sampled`). `exact` enumerates the game; when the root's deals cannot be
  enumerated it refuses before solving, with a message that names
  `--br-mode sampled` and `--br-mode auto`. `auto` tries exact and falls back
  to sampled, and the report says which ran (`br_mode=`). A tree-driven river root over explicit
  Hold'em ranges of equal weight enumerates its deals, so `--br-mode exact`
  measures it exactly (issue #579); other Lane B roots still deal by sampling
  and refuse `exact`.
- `pe_preflop_solve` accepts `--target-nash-conv-mbb N` and
  `--target-max-br-gap-mbb N`; its final `guarantee=...` line appends
  `nash_conv_raw`, `nash_conv_mbb`, `max_br_gap_mbb`, `mean_br_gap_mbb`,
  `unit`, `measurement_iteration`, `sample_count`, `metrics_available` and
  `br_estimator`; the JSON report carries the same fields under `metrics`.
- The Studio final summary shows the guarantee, the measurement mode, the
  aggregate and the worst player's gap, so a small sum cannot hide one badly
  exploitable player. When the solver reports `metrics_available=0` — a run
  that ended before the first best-response measurement, typically on the
  memory budget — there is no measurement to show, so the summary says so
  rather than printing the block's zeros as a result. The live view reads the
  same statement off the heartbeat (`br_mode=unmeasured`) and holds the value
  back the same way until the first measurement lands.
