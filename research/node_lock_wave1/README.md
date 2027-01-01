# PLO4 node-lock reference

This synthetic fixture supports the work in
[#789](https://github.com/jejellyroll-fr/poker-eval/issues/789). It is an
independent reference, not a certificate for the v3 traversal. No private
histories, external solver output or reserved campaign results are used.

## Full ordered showdown enumeration

The flop is Ks 9d 6d. The explicit four-card weighted ranges are in `plo4.py`.
Each compatible pair has probability proportional to the product of its
weights. Colliding pairs are discarded before normalization. Each legal ordered
turn/river has probability 1/(41 × 40) conditional on the pair. All such
runouts are evaluated. The public-only, one-hand and two-hand counts are
2352, 1980 and 1640 respectively. The 820 unordered boards are not used to
collapse strategic decisions.

The reference compares all 6 × 10 choices of two hole cards and three board
cards with a five-card rank tuple, including the ace-low straight. Ties split
the pot. `Betting` tracks the pot, street and total contributions, player
order and a pot-limit raise. The starting pot is 10 BB, with 5 BB already
contributed by each seat and 100 BB behind. Rake is zero. Net payoffs subtract
each seat's initial 5 BB and subsequent contributions, so their sum is zero.
The listed lines include a half-pot river bet, a pot river bet with fold/call
or pot raise, and earlier pot bets followed by checkdowns. They are prescribed
lines, not optimal strategies. The action menu is a bounded abstraction with
one pot raise per street and no all-in under-raises.

The result file contains exact rational weights, outcomes, conditional ranges
after each turn, a specification digest and prescribed-line EVs. Regenerate
and test from the repository root with

```sh
python3 -m research.node_lock_wave1.plo4
python3 -m unittest discover -s tests -p 'test_node_lock_plo4*.py' -v
```

## Restricted strategic game

`plo4_modes.py` builds a separate three-street game with public turn cards
2d/2s and public river cards 3d/3s. Conditional on the private pair, chance
chooses uniformly among legal cards in the corresponding set. All other
turns and rivers are excluded. This is a different chance law from the
full ordered enumeration above. There are 44 legal private/public scenarios.
The action menu is check, pot bet, fold, call, and one pot raise on the river.
Earlier raises and other sizes are excluded. OOP acts first on each street.

An information set contains the acting player's own hand, public action
history and only the board cards revealed at that point. It excludes the
opponent's hand and future cards. Perfect-recall sequences are constrained
by flow conservation. The payoff matrix sums chance-weighted terminal net
payoffs. SciPy's HiGHS linear programming solver computes both players'
maximin policies. Separate linear programs calculate unilateral best responses.
The reported flow, valuation, duality and admissible-deviation residuals are
checked against 1e-8 BB or probability units, as applicable.

Mode A allows both players to act freely. Mode B fixes OOP to 80% fold,
20% call and 0% raise after five checks and an IP pot bet on turn 2d.
All other decisions remain free. Mode C fixes OOP to the same lock and to
the selected A behavioral policy at every other information set. A zero
parent sequence in A uses a uniform fallback. IP then best-responds to that
fully frozen opponent. The particular A policy and off-path fallback can affect
C. An unrestricted OOP deviation gain in B is reported separately from the
admissible gain. B is not an equilibrium certificate for the unrestricted game.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -m research.node_lock_wave1.plo4_modes --summary
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -m research.node_lock_wave1.plo4_modes
```

The optional SciPy dependency is needed only for the strategic LP. Without it
the corresponding unit test is skipped. The full command reports reached
information sets, conditional action EVs, policies, and public reach. The
summary includes a digest of those rows and the reached lock rows. These
values describe this restricted game and do not establish full PLO4
equilibrium or v3 lock propagation.

## Expanded strategic coverage

The independent reference also solves four bounded games in
`plo4_coverage.py`. The progression adds earlier pot raises, a third turn
and river card, then half-pot bets. The original game has 44 legal private
and ordered-public scenarios. The expanded chance law has 102. Each scenario
is weighted by the compatible private-pair mass and the legal conditional
turn and river probabilities.

The report in `coverage.json` records A/B/C values, residuals, decision-visit
weighted street values and action frequencies. Range drift is the total
variation of the acting player's conditional hand distribution at a common
public decision. A decision with zero reach in either policy is undefined.
The compact report lists the five largest defined drifts and a digest of all
rows. The full command includes every row.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -m research.node_lock_wave1.plo4_coverage
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -m research.node_lock_wave1.plo4_coverage --full
python3 -m unittest discover -s tests -p 'test_node_lock_plo4*.py' -v
```

The expanded game still restricts public cards, bet sizes and raises to one
pot raise per street. It does not certify full-deck strategic play, all
legal pot-limit sizes, under-raises, or the production traversal on the
expanded menu. Full ordered showdown enumeration above remains separate
from this strategic LP.

## Product evaluator comparison

The adapter calls the repository's `StdDeck_OmahaHi_EVAL` solely for
differential testing. It compares relative ordering and ties across every
legal ordered deal in the full fixture. On macOS, build outside the source
tree with

```sh
mkdir -p "$BUILD_DIR"
cc -dynamiclib -fPIC -O2 -Iinclude research/node_lock_wave1/production_probe.c \
  src/core/t_nbits.c src/core/t_straight.c src/core/t_topcard.c \
  src/core/t_topfivecards.c src/core/t_botcard.c src/core/t_botfivecards.c \
  src/core/t_cardmasks.c -o "$BUILD_DIR/probe.dylib"
python3 -m research.node_lock_wave1.compare_production "$BUILD_DIR/probe.dylib"
```

On Linux use `-shared` in place of `-dynamiclib`; set `BUILD_DIR` to an
isolated directory before running. The independent Python ranking never
calls the product evaluator. This comparison does not test the vector
showdown aggregation or any traversal backend.

## Provenance

The Python reference, tests, C adapter and this documentation were written
with Codex assistance for the synthetic specification in issue #789.
Generated JSON files come from the commands above using the embedded
fixture and, for the LP summary, SciPy/HiGHS. The adapter links existing
repository evaluator sources and preserves their existing license terms.
No third-party source code or datasets are copied into these files.
