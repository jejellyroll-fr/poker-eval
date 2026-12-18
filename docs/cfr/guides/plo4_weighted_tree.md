# PLO4 river weighted ranges and versioned tree (issue #629)

`pe-plo4-lane-a` can declare a heads-up PLO4 river game with explicit
weighted four-card ranges and a versioned pot-limit betting tree.  The legacy
seeded range and single-bet tree remain the default when none of the new
options are given.

## Explicit weighted ranges

`--range0` and `--range1` take a comma-separated list of concrete four-card
hands with an optional weight:

```text
--range0 "AsAhKdQd:2,AsKhQcJc:0.5,QcQdJcJd:0,KcKd7h6h:1.5"
--range1 "AhAcQdJd:1,KhQhJhTh:2,AcAd7c6c:1,9s9h8s7s:1"
```

The contract is:

- Card order inside one hand is free.  Cards use the solver index
  `rank + 13 * suit` (`2c = 0`, `As = 51`), and hands are sorted by their
  card mask.  The canonical hash is therefore independent of input order.
- A missing weight means `1.0`.  Weights must be finite and non-negative;
  `NaN`, infinities and negative values are rejected.
- Zero weights are retained as declared, disabled combos.  They stay in the
  range hash and width, but are not live and never get legal-deal mass.
- A duplicate hand in one list, a duplicate card inside a hand, a card on
  the board, a non-four-card token and the empty list are rejected.
- The declared weights are used as priors.  The game conditions on legal
  ordered pairs `(combo0, combo1)` with disjoint cards off the board; the
  normalized joint mass is reported as `joint_mass`.  If no legal pair has
  positive weight, the solve or evaluation fails with an invalid-config
  status instead of producing a zero-mass result.
- The canonical range hash is SHA-256 over `pe-plo4-weighted-range/v1`, the
  combo count and each sorted combo's four card indices plus the IEEE-754
  weight bits.

Both seats are required together.  The solver pads the shorter range with
zero-mass board hands internally, as in the legacy certifier.

## Versioned tree

`--bet-fractions` enables tree schema `pe-plo4-river-tree/v1`.  The default
fractions are half pot and pot; `--raise-fractions` sets the raise fractions
separately (`none` disables raises).  `--tree-version 1` is accepted; other
versions are rejected.

| Field | Default / option | Rule |
|---|---|---|
| Version | `--tree-version 1` | Only version 1 is accepted. |
| Seats | 2 | Heads-up only. |
| Pot, invested, stacks | `--pot`, `--invested`, `--stack` | Must be finite and positive for stacks; invested non-negative. |
| First to act | `--first-to-act` | Seat 0 or 1. |
| Rake | `--rake-fraction`, `--rake-cap` | Fraction of a contested showdown pot, capped; `0` cap means uncapped. Folds are not raked. |
| Bet fractions | `--bet-fractions LIST` | Each opening bet is `fraction * pot`, capped by the stack. |
| Raise fractions | `--raise-fractions LIST` | Each raise increment is `fraction * (pot + outstanding call)`, capped by the stack. |
| Pot-limit | always on | A raise increment may not exceed `pot + outstanding call`. |
| Minimum raise | `--min-raise CHIPS` | Default is the big blind. Non-capped sized bets/raises below it are omitted; an opening bet below it at the root is rejected. |
| Stack cap | effective stacks | Every commitment is capped by the acting player's remaining stack. |
| Rounding | `--rounding CHIP` | Non-capped sized bets/raises round down to a multiple of the chip step; all-ins use the exact remaining stack. |
| Reopening | rules kernel | Only a full raise reopens betting; a short all-in does not. |
| Short all-in | enabled by default; `--no-short-all-in` drops it | A stack-capped bet/raise below `min_raise` is legal as an all-in unless disabled. |
| Explicit all-in | `--all-in` | Adds a separate all-in action when no sized action already commits the whole stack. |
| Raise cap | `--raise-cap N` | `0` means unlimited; otherwise caps full raises per street. |

Candidate actions are deduplicated by their committed chips: two sizes that
cap to the same all-in, or a capped size and an explicit all-in, produce one
action.  Action IDs are stable strings: `check`, `fold`, `call`,
`call-all-in`, `bet:<fraction>`, `raise:<fraction>` and `all-in`.  Decision
nodes are numbered in deterministic preorder and the path string (`r`,
`r/check`, `r/check/bet:0.5`, ...) is stable for a declared tree.

All accounting goes through the shared `pe_betting_state` rules kernel.
Every node conserves `stacks + pot`; fold payoffs are net of each player's
investment and sum to `pot - rake - invested0 - invested1`.  The tree hash is
SHA-256 over the versioned canonical config and every node's state, actions
and child IDs.

## Manifest

`--tree-manifest PATH` writes the canonical `pe-plo4-river-tree/v1` manifest.
It contains:

- the tree configuration, `tree_hash`, decision/terminal counts and maximum
  action count;
- each seat's declared/live combo counts, weight sums and `range_hash`;
- every node with its state, legal actions (stable ID, kind, committed
  amount, target contribution, size fraction, all-in flag, child ID), and
  for terminals the kind, winner, pot, invested amounts, rake and fold
  payoff.  Showdown payoffs are left as `null` because they depend on the
  cards; they use the declared pot and showdown operator.

This manifest is the input surface for independent certification; exact
best-response certification of frozen strategies on this tree is implemented
by issue #632, documented in [plo4_tree_certification.md](plo4_tree_certification.md).

## Legacy one-size fixture

The legacy fixed-bet tree is reproduced by a one-fraction tree with raises
disabled and the fixed bet equal to the pot:

```text
--pot 63 --stack 68.5 --invested 0 --big-blind 2 --first-to-act 1
--bet-fractions 1 --raise-fractions none --min-raise 63
--no-short-all-in
```

That tree has the same four decision nodes and two actions per decision as
the legacy tree.  `tests/test_plo4_river_tree.c` evaluates both on the same
asymmetric weighted ranges and checks that joint mass, policy values, best
response values and NashConv agree.  Legacy CLI runs that do not pass
`--bet-fractions` keep the old output and seeded ranges unchanged.

## Published multi-size manifest

`docs/cfr/research/plo4_river_multi_size_manifest.json` was generated with:

```bash
pe-plo4-lane-a \
  --pot 20 --stack 80 --invested 0 --big-blind 2 \
  --first-to-act 1 --bet-fractions 0.5,1 --min-raise 2 \
  --combos 8 --iterations 2 --exploitability-interval 2 \
  --range0 "AsAhKdQd:2,AsKhQcJc:0.5,QcQdJcJd:0,KcKd7h6h:1.5" \
  --range1 "AhAcQdJd:1,KhQhJhTh:2,AcAd7c6c:1,9s9h8s7s:1" \
  --tree-manifest docs/cfr/research/plo4_river_multi_size_manifest.json
```

For a 20 bb pot and 80 bb stacks with half-pot/pot bets and raises to all-in,
the declared tree has 69 nodes: 24 decision nodes, 45 terminals and at most
4 actions at a decision.  That decision count matches HydraSolver's reported
"24 decisions" for its 20 bb / 80 bb PLO4 river spots.  The match is only of
the declared tree shape under our rules: Hydra has not published its exact
tree export, ranges, minimum-raise/rounding choices or rake, and our example
uses explicit small weighted ranges rather than ~19k-hand top-centre ranges.
External comparability therefore stays false; this manifest is not a
reproduction of Hydra's benchmark.

## Checks

- `tests/test_plo4_river_tree.c` covers range validation and canonical
  hashes, the 20/80 tree actions and chip conservation, deduplication, short
  all-ins, rounding, rake, rejection of illegal configs, empty legal
  support, the legacy fixture and the manifest.
- `benchmarks/solver/check_lane_a_multi_size.py` runs the CLI, validates the
  manifest and its published copy, and checks that invalid range/tree inputs
  fail.
