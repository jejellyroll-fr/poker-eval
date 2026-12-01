# Sequence-form equilibrium reference

This optional, bounded oracle addresses the missing tree-to-sequence-form
reference in #344. It enumerates legal histories and chance probabilities
through OpenSpiel, checks perfect recall at every information set, builds both
players' realization-flow constraints and the payoff matrix independently of
the poker-eval traversal, then solves the two saddle LPs with SciPy HiGHS.
The resulting realization plans are converted to behavior policies; zero-reach
information sets use a uniform legal-action policy and are counted explicitly.
An independent exact best response reports exploitability of the converted
profile; it uses OpenSpiel's best-response implementation when supported and
the sequence-form LP fallback otherwise.

The existing `tests/game_theory/analytical_oracles.c` simplex remains the
small dense normal-form matrix-game reference. Its 2x2 benchmark does not
enumerate extensive-form histories or impose player realization-flow
constraints, so this tree exporter fills that separate gap without duplicating
the matrix solver.

The runner is deliberately outside `src/solver`, with Python dependencies
isolated in a pinned Docker image. Tree enumeration, sequence counts, payoff
cells, and the aggregate dense flow/LP constraint matrices have explicit
limits; the dense allocation estimate is checked before those arrays are
created. It rejects simultaneous, multiplayer, and non-zero-sum
games; it does not certify abstracted games or arbitrary PLO ranges. The
separate PLO runner only handles the explicitly bounded weighted fixtures
described below.
OpenSpiel and its game tree are a research dependency, not a mandatory build
dependency. The SciPy solver reports feasibility residuals and the two
independently optimized game values so a numerical disagreement remains
visible.

## Run

```sh
research/sequence_form/run.sh
research/sequence_form/run.sh --game leduc_poker --max-nodes 200000
```

With no game argument, the runner loads the shared `kuhn_poker_v1` manifest.
Reports include its SHA-256 and source when that fixture is active. An explicit
different `--game` loads that OpenSpiel game without claiming the Kuhn fixture;
`--game` and `--fixture` must identify the same game when used together.

The bounded Leduc reference has a pinned shared manifest as well:

```sh
research/sequence_form/run.sh \
  --fixture research/fixtures/leduc_poker_v1.json \
  --max-nodes 200000 --output /output/leduc_sequence_form.json
```

The manifest records the OpenSpiel version, default Leduc game configuration,
two-player sequential zero-sum semantics, and fixture identity. Its SHA-256 is
included in the oracle report, so comparisons can identify the exact fixture
description used. The pinned OpenSpiel implementation supplies the betting and
chance rules; this fixture does not claim an independent external-solver
cross-check or certify larger Leduc trees beyond the configured resource
limits.

The sequence-form lane also includes hand-readable weighted NLHE river and
turn fixtures. The river ranges include a blocker collision and a tied
K-high-straight deal; the turn fixture enumerates the remaining river chance
cards. Both are expanded to the reach-vector format expected by OpenSpiel
Universal Poker. Zero-probability chance branches are validated and omitted
from tree enumeration; they cannot affect the finite game's payoff or
certificate. Small supports use bounded exhaustive pure-strategy best
responses; larger supports use OpenSpiel's exact best response, with an exact
sequence-form LP fallback for poker subgames whose zero-mass chance branches
are invalid states in OpenSpiel's generic traversal. Use either fixture with:

```sh
research/sequence_form/run.sh \
  --fixture research/sequence_form/fixtures/weighted_nlhe_river_v1.json
research/sequence_form/run.sh \\
  --fixture research/sequence_form/fixtures/weighted_nlhe_turn_v1.json
```

These are bounded NLHE fixtures, not coverage of full-range chance
distributions or rational reference checks. Their optional Gambit comparison
is described below; broader poker ranges remain follow-up work for #344.

`plo_reference.py` adds an independent PLO4/PLO5/PLO6 terminal-deal reference
for weighted river and turn ranges. It filters blockers, enumerates legal
turn rivers, evaluates Omaha high with exactly two hole cards and three board
cards, and reports normalized deal probabilities and zero-sum showdown
payoffs. `plo_game.py` maps each bounded manifest scenario to a small
research-only one-street game, which is not a pot-limit betting engine or a
production adapter.

`plo_game.py` adapts each weighted fixture scenario into a tiny OpenSpiel
two-player game with one betting street: check, bet, fold, and call. Private
hands stay hidden, while the board and public action history form the
information state. This game can be passed directly to `SequenceFormOracle`
for a bounded sequence-form LP and exact best-response report. Its fixed
check/bet/call payoff model is a research subgame, not a pot-limit betting
engine or a production adapter. `run_plo.sh` applies the sequence-form oracle
to all six turn and river scenarios and
writes full LP certificates and behavior policies to
`/tmp/poker-eval-sequence-form-results/plo_subgames.json`:

```sh
research/sequence_form/run_plo.sh
```
Pass one or more `--fixture PATH` options to select manifests. The runner uses
the same bounded oracle limits as the general runner and records each
scenario's fixture hash, LP value, residuals, duality gap, and best-response
exploitability.

Versioned manifests in `fixtures/weighted_plo4_showdown_v1.json`,
`fixtures/weighted_plo5_showdown_v1.json`, and
`fixtures/weighted_plo6_showdown_v1.json` each include turn and river scenarios
with asymmetric ranges, blocker exclusions, and a tied river deal. The loader
records each manifest SHA-256 and checks that the scenario street, board size,
and private hand size agree.

By default, JSON is written to `/tmp/poker-eval-sequence-form-results/report.json`.
The `policy` array contains each player's realization-derived behavioral
policy. `duality_gap`, both flow residuals, LP inequality residuals, exact BR
exploitability, node/sequence counts, and zero-reach information-set counts
are included in the report. These fixtures cover only the listed bounded
weighted ranges; broader range coverage, rational reference checks, and deeper
betting subgames from #344 remain follow-up work.

The oracle now rejects a result unless both realization plans are finite and
nonnegative, both flow systems and LP inequalities meet the `1e-7` residual
tolerance, the saddle LP values agree within that tolerance, every behavioral
row is a normalized distribution, and the original-game exact BR exploitability
is within tolerance. It also recomputes the reconstructed profile's expected
payoff on the original game tree and requires agreement with the LP game value.
Behavior conversion checks flow error in realization-mass units before
normalizing, so tiny positive parent reaches are not rejected due to amplified
rounding. The research-only mutation suite checks valid Kuhn output and verifies
that corrupted chance-probability mass, behavior probabilities, realization
flow, sign-flipped or positively rescaled payoff exports are rejected:

```sh
research/sequence_form/run.sh --self-test
```

These are negative checks for the bounded reference, not a proof of poker-wide
correctness or a replacement for broader weighted ranges and rational
reference fixtures.

The separate `Sequence-Form Research Oracle` workflow runs this tiny mutation
suite and the AKQ exact-value comparison when oracle code, manifests, or the
workflow itself change. It stays outside the normal C/C++ build matrix and does
not add OpenSpiel, SciPy, or Gambit to production dependencies.

## Optional Gambit cross-check

When the optional `pygambit` package is installed alongside the pinned research
dependencies, enable the in-process Gambit LP cross-check in `solve.py`:

```sh
python research/sequence_form/solve.py \
  --fixture research/fixtures/kuhn_poker_v1.json \
  --gambit-lp \
  --output /tmp/kuhn_gambit_crosscheck.json
```

The adapter exports the bounded game in Gambit's
[EFG 2 format](https://gambitproject.readthedocs.io/en/stable/formats.efg.html),
parses it with [`pygambit`](https://gambitproject.readthedocs.io/en/stable/pygambit.api.html)
and calls its `nash.lp_solve` API for a behavior equilibrium, then evaluates that policy on the
original OpenSpiel tree. It compares game value with the SciPy/HiGHS oracle and
checks exploitability with OpenSpiel's independent exact best response. It
does not compare action frequencies, so another valid equilibrium is accepted.
PyGambit remains optional and is only imported when the flag is enabled. Both
the format-specific EFG reader and the earlier `Game.read_game` API are
supported, so the pinned Python 3.8 research image can use a compatible legacy
PyGambit release while newer environments can use the current API.

The weighted PLO4/PLO5/PLO6 turn and river subgames accept the same optional
cross-check. This runs Gambit's LP solver for each selected scenario and adds
its value difference and original-game best-response gap to the report:

```sh
research/sequence_form/run_plo.sh --gambit-lp
```

PyGambit and its compiler toolchain are required only for this optional command;
the normal research container and CPU-only production builds do not depend on
them.

## AKQ exact-value cross-check

`akq_game.py` encodes the one-street AKQ check-or-bet tree with all six ordered
private-card deals and hidden-card information states. `run_akq.sh` solves it
through the same sequence-form LP and exact best-response path, then compares
the first player's value with the exact `-1/18` reference already recorded by
the analytical AKQ oracle. Its CFR-derived bluff and call frequencies remain
approximate strategy observations; this cross-check compares only the exact
game value and exploitability.

```sh
research/sequence_form/run_akq.sh
```

## Mirror-Prox reference

`research/sequence_form/run_mirror_prox.sh` runs an F64 Euclidean Mirror-Prox
reference on the same realization-plan polytopes. It uses extragradient steps
with SLSQP Euclidean projections and reports the exact sequence-form saddle
gap, the independent best-response exploitability, and the #344 LP reference
value. The ergodic average is taken over extragradient midpoint realization
plans. A Frobenius-norm bound sets a conservative step size.

```sh
research/sequence_form/run_mirror_prox.sh --iterations 500
```

The no-argument game selection uses the same `kuhn_poker_v1` manifest as the
sequence-form LP, Deep CFR, and fictitious-play runners; the report records the
fixture ID and SHA-256.

This is a small-game research reference. SLSQP projection cost makes it
unsuitable for large poker trees. It is Euclidean Mirror-Prox over realization
plans, not the treeplex-entropy EGT method. The separate EGT reference below
uses generic Euclidean prox operations and remains a small-game baseline. No
production default changes.

## Excessive Gap Technique reference

`research/sequence_form/run_egt.sh` runs the basic alternating-shrink
Excessive Gap Technique from Hoda, Gilpin, and Peña (2010) on the same bounded
sequence-form polytopes. It uses F64 Euclidean prox functions and projects each
prox point onto the realization-flow constraints with SLSQP. It reports an
independently LP-computed saddle gap and OpenSpiel best-response exploitability.

```sh
research/sequence_form/run_egt.sh --iterations 200
```

The reported classical EGT gap bound assumes exact prox operations; the
numerical SLSQP projections are approximate, so the report marks that bound as
conditional and treats the measured LP saddle gap as the empirical result.
This implementation uses a generic Euclidean prox on the realization-plan
polytope, not the more efficient dilated-entropy treeplex prox or aggressive
EGT heuristics. Dense payoff and projection costs keep it limited to small
games. Reference: [Hoda et al. (2010)](https://doi.org/10.1287/moor.1100.0452).
