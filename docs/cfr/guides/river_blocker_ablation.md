# PLO4 river blocker-ablation benchmark (#555)

`research/strategy_generalization/river_blocker_ablation.py` is an offline
research adapter for the river blocker-ablation heuristic family in #555. It
compares four policies on bounded heads-up PLO4 river contexts and does not add
a CFR engine, runtime dependency or live assistance.

## Compared policies

The fixture declares all contexts, ranges, legal actions, economic parameters,
models and tuning budgets. Each candidate arm uses explicit features:

- `frozen_equilibrium_reference`: exact mixed equilibrium of the declared
  reduced one-decision normal-form game. The opponent columns are pure
  fold/call/raise responses to a hero bet; hero check ends in showdown. This is
  not a full-tree PLO4 equilibrium certificate.
- `blocker_blind_population_heuristic`: aggregate fold/call/raise frequencies
  plus blocker-blind full-range check and call averages. It retains showdown
  strength and excludes all hero blocker removal, fold-conditioned blockers,
  unblocker effects and per-combo response policies.
- `nuts_blocker_only_heuristic`: additionally removes only hero-blocked
  top-ranked opponent combos from the range average. It excludes non-nuts
  blockers, fold-conditioned blockers, unblocker fold-removal effects,
  compatible fold/call/raise masses and per-combo response policies.
- `full_conditional_feature_policy`: exact compatible range, per-combo model
  responses, compatible action masses and exact check/bet EVs. It includes
  fold-removal and unblocker effects but never reads the hidden opponent combo.

All candidate arms use the same declared safety-margin tuning grid, tuning
state budget and feature budget. Tuning uses development contexts and nominal
models only. The selected margins are frozen before held-out context and model
evaluation.

## Report metrics

For each context, model, mode and arm, the report gives:

- fixed-model evaluation (choices frozen from the context nominal model) and
  bounded adaptation (choices using the target model's aggregate frequencies
  or features), reported separately;
- weighted coverage, abstentions, candidate/reference/baseline/full-conditional
  EV, local regret, signed EV delta and signed relative policy loss against the
  frozen reference;
- decision flip count and rate against the reference action with tie tolerance;
- baseline-relative recovery with explicit numerator, denominator and
  `resolved`/`inconclusive` status;
- near-indifference and far-from-threshold strata from the exact best-versus-
  second-best action-EV gap;
- non-inferiority margin and absolute per-row loss-ceiling status, including
  `inconclusive` when coverage is below the declared minimum;
- in-domain versus held-out context summaries and nominal/compatible/
  held-out/misspecified model summaries.

Equal action policies give exactly zero signed and relative loss, even when
individual combo EVs differ. Zero compatible range mass is reported as an
abstention with unavailable EV, not as a fabricated value.

## Fixture and reproduction

The versioned fixture is
`research/strategy_generalization/fixtures/river-blocker-ablation-v1.json`. It
contains a development context (`2c7d9hKs3d`) and a rank-shifted held-out
context (`5cTdQh3s6d`) with distinct board/range family labels. All contexts
keep the same actions (`check`, `bet:10chips`, `bet:20chips`), pot, stack, rake
and hero reach.

```sh
python3 research/strategy_generalization/river_blocker_ablation.py \
  research/strategy_generalization/fixtures/river-blocker-ablation-v1.json \
  --output build/river-blocker-ablation.json
```

The independent test oracle checks reduced-game equilibrium certificates,
exact action EVs, blocker-conditioned averages, all row and aggregate metrics,
tuning on development nominal models only, the blocker-blind/nuts-only
invariance to per-combo policy changes at equal aggregate frequencies, fixed
versus adapted choices, held-out labels, zero-compatible-mass abstention and
malformed-campaign rejection:

```sh
python3 tests/test_strategy_river_blocker_ablation.py
```

For the checked-in synthetic fixture, the selected safety margins are `1/2` for
the blocker-blind and nuts-only arms and `0` for the full conditional arm. On
the development nominal model, adaptation gives weighted EV `5.35` for the
blind/nuts arms (local regret `0.916667`, two flips, non-inferiority `fail`)
and `6.266667` for the full conditional policy (zero regret, non-inferiority
`pass`). The frozen reference has EV `3.8`. On the development
`compatible-raised` model, fixed full-conditional EV is `6.266667` while
adaptation gives `7.766667`; this keeps fixed-model evaluation separate from
adaptation sensitivity. Several baseline-relative recovery groups are
`inconclusive` because the reference does not improve over the uniform
baseline; they are kept as explicit negative findings.

## Limits

The reference equilibrium is exact only for the declared reduced
one-decision normal-form game. Full-tree PLO4 best-response quality remains
with the existing #555 bounded certifier and is marked unsupported in this
adapter. The fixture is synthetic; held-out contexts and model splits do not
establish population validity, global exploitability, transfer to other
boards/games, or LLM candidate-generation performance. The Python heuristics
reuse retained-value and scorecard budget semantics but do not claim a C
scorecard artifact.
