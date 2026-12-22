# Conditional action-EV correction (#555)

## Defect and validation

`export_decision_rows()` enumerates `combo` in the acting player's range and
`other` in the opponent's range. `node_value(hero, hero_combo,
opponent_combo)` already takes indices in that hero-relative order. The old
seat-1 special case reversed the pair, indexing a hero range with an opponent
index. Seat 0 used the right order.

The exporter now passes `(combo, other)` for both seats. The regression uses
unequal range sizes and weights. Running the internal-node oracle against the
historical exporter at `1faf06b5` fails the seat-1 subtests; the first observed
action-EV mismatch is `20.0` versus direct pair enumeration at
`16.91178660422537` chips. Independent row-oracle coverage checks both seat
orientations, per-combo action EVs, variable action probabilities, and the
weighted root identity with a `1e-10` chip tolerance.

The existing policy-value recomputation did not expose the defect because it
traverses the frozen strategy directly. It does not aggregate the exported
conditional action-EV rows consumed by scorecard/rule fitting and transfer.

## Root reconstruction before and after

The committed pre-correction v1–v4 row reports failed the root identity for
all nine profiles. Representative old values (certified → row-reconstructed)
were:

| Profile | Before correction |
|---|---:|
| v3 profile 0 | -0.8006897 → 1.9189098 |
| v3 profile 1 | 9.3138394 → 38.9453003 |
| v4 profile 0 | 27.3991751 → 38.1128467 |
| v4 profile 1 | 34.4590259 → 14.2112089 |

After regeneration, the independent row aggregation matches the certified
root EV for all nine profiles. The maximum absolute difference is
`3.552713678800501e-15` chips, below the `1e-10` tolerance. Reproduce with:

```sh
python3 research/strategy_generalization/audit_root_ev_from_rows.py
```

## Corrected fitted-policy certification

Corrected per-profile `(source NashConv, fitted NashConv, delta)` in chips:

| Profile | Corrected values | Interpretation |
|---|---:|---|
| v1 multi-size 0 | 5.9355361, 5.8274453, -0.1080908 | fitted policy better |
| v1 multi-size 1 | 3.6579170, 27.6272360, +23.9693190 | fitted policy worse |
| v2 mixed-size 0 | 2.4426516, 4.4507487, +2.0080971 | worse |
| v2 mixed-size 1 | 5.0059912, 7.7312774, +2.7252862 | worse |
| v2 mixed-size 2 | 2.9429182, 16.1047678, +13.1618495 | worse |
| v3 two-raise 0 | 1.7903774, 1.8080884, +0.0177109 | worse |
| v3 two-raise 1 | 11.9788164, 14.2201172, +2.2413008 | worse |

Thus six of seven fitted policies have greater target-tree NashConv and one
has lower NashConv. This is equilibrium quality on the declared river trees,
not fixed-opponent realized EV loss.

## Corrected complete transfers

The three supported complete transfers remain worse than their target solver
profiles by target-tree NashConv, with corrected deltas `+163.5187135`,
`+21.3943179`, and `+16.7376015` chips. One transfer remains unsupported for
uncovered target categories. Transfer conclusions are bounded to the exact
declared tree and mapping; no population or economic-EV claim follows. PR
#700 now verifies identity and certified decision-signature mappings on the
same 20 decisions. At target node 15, they select source nodes 15 and 9,
respectively, with local regret `11.85709` versus `0.0` chips and a different
action distribution on one of four combos. The saved complete-policy artifact
matches the diagnostic rule mapping on 20/20 nodes, but is still provisional
until a full certificate rerun uses the shared canonical resolver.

## Bounded fixed-opponent root EV follow-up

PR #704 measures the target solver, target-fitted policy and source-row
made-category argmax transfer on the v4-to-v3 PLO4 target tree. Each arm
replaces one target seat while the opponent remains the target solver policy.
Across both seats, policy hashes and full tree/range provenance are persisted;
an independent compatible-pair traversal matches the native certifier within
`7.11e-15` chips.

| Target seat | Target solver EV | Target-fit EV (delta vs reference) | Transferred EV (delta vs reference) | Simplification loss | Additional transfer loss |
|---|---:|---:|---:|---:|---:|
| 0 | 42.68616061 | 42.40534229 (`-0.28081832`) | 45.95307911 (`+3.26691850`) | `+0.28081832` | `-3.54773614` |
| 1 | 9.31383939 | 9.78541861 (`+0.47157922`) | 15.91105212 (`+6.59721273`) | `-0.47157922` | `-6.12563351` |

Loss is defined as reference EV minus candidate EV, so negative values are
allowed. The loss decomposition identity holds by construction for each seat.
Identity and certified node mappings produce identical root EV in this exact
experiment, despite differing action distributions on one combo at node 15;
that node has zero compatible joint reach here. This source-fitted rule family
and single context do not establish universal transfer behavior. The full
certified-policy NashConv artifact has not yet been regenerated with the
shared resolver, and deterministic baselines and other source-fit families
remain outstanding. See the report in PR #704 for commands and hashes.

## Before/after scientific interpretation

- **Fitted-policy quality:** the former conclusion that all seven fitted
  profiles had higher NashConv changes. Corrected results are six worse and
  one better (`plo4-solver-multi-size-0`, delta `-0.1080908` chips).
- **Local held-out transfer:** 10 of 12 pairs still have higher held-out than
  in-domain local regret; coverage remains `0.1583886`–`1.0`, and maximum
  local regret remains `176.7465`. The maximum signed EV delta changes from
  the pre-fix `+186.5959` to `+12.7131` chips; corrected range is
  `-176.5393`–`+12.7131`.
- **Complete transfer:** direction is unchanged for the three supported cases
  (all have higher target-tree NashConv), but magnitudes change substantially.
  The fourth remains unsupported.
- **Inconclusive:** the bounded #704 experiment isolates simplification and
  additional transfer loss for one source-fit family against a fixed opponent,
  but does not cover deterministic baselines, other contexts or population
  transfer. No general economic-loss conclusion follows.

## Regenerated artifacts and tests

Regenerated row/fit reports v1–v4, fitted-policy certifications v1–v3,
local/cross-context transfer report, and complete transferred-policy report.
The refreshed hashes are embedded by the generators; no numerical JSON was
manually edited. Current focused verification passes:

- `test_strategy_solver_profile_rows.py`: 11 passed.
- `test_strategy_solver_policy_certification.py`: 10 passed.
- `test_strategy_solver_profile_transfer.py`: 13 passed.
- `test_strategy_solver_complete_policy_transfer.py`: 11 passed.
- Focused CTest for those four targets: 4/4 passed.
- `git diff --check` and root reconstruction pass.

The independent internal-node continuation-EV oracle passes for both seats,
deterministic asymmetric fixtures, ties/folds/showdown/continuation, blocker
compatibility, and a zero-reach case. Fixture-sensitivity checks show that
wrong opponent conditioning, action reordering, payoff sign reversal, ignored
blockers, and dropped action-probability weighting produce different values.
The weighted root mutant yields `7.5` rather than `6.25` chips. Only the
historical seat-index defect has been executed as a source-level mutant; the
other mutations are fixture-sensitivity assertions, not source mutation runs.
Full local CTest passed all 543 registered tests; GPU/optional differential
cases were skipped or disabled without required hardware/configuration. On
the latest PR #699 head, GitHub jobs are queued after test-only commits; no
failure is reported yet.
