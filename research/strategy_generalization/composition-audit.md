# Composition and economic-loss audit for #555

## Scope

The checked-in exact certificates evaluate complete policies on bounded PLO4
river trees. They establish best-response gaps and NashConv for the declared
tree, ranges, and chance outcomes. The cross-context transfer reports also
certify a transferred complete policy on each compatible target tree. These
are meaningful root-of-the-declared-river-tree comparisons, but they are not
multi-street root EV experiments.

## Corrected bounded findings

The v1, v2, and v3 fitted-policy reports together contain seven fitted
policies; the v3 JSON alone contains only its two v3 profiles. After row
regeneration, six of seven have higher target-tree NashConv and one is lower.
The exact per-profile values are recorded in `numerical-correction-report.md`
in PR #699.

`results/solver-complete-policy-transfer-plo4-v1.json` now records three
supported cross-context transfers and one unsupported transfer. The supported
policies have complete target-row coverage and are exactly certified on the
target tree. Their corrected transferred-minus-target-reference NashConv
changes are positive (worse): `+163.5187135`, `+21.3943179`, and
`+16.7376015` chips. One transfer remains unsupported.

## Missing control and unsupported composition

The current artifacts do not fit an identically budgeted simplified policy
directly on each target profile. Therefore the decomposition

`target simplification loss` versus `additional transfer loss`

is not identified by the existing paired source/transfer certificates. Nor
does the current evaluator compose policies across independent streets while
propagating policy-dependent reach and opponent-range drift. No multi-street
real-card root EV or fixed-opponent economic-loss result is available here.

The bounded exact river evaluator could support a controlled river-only
target-fit comparison, but it cannot establish multi-street composition. A
separate implementation must expose matched source-fit, target-fit, and
transferred policies with the same tree, ranges, legal actions, and complexity
budget before claiming transfer attribution. Root economic loss additionally
needs a declared opponent profile and fixed-opponent evaluation; it must be
reported separately from NashConv/exploitability.

## Closure classification (numerical items pending)

- Complete-policy exact certification on bounded PLO4 river trees: **VERIFIED** after corrected artifact regeneration and independent root/internal EV oracles; GitHub CI pending.
- Complete target certification under the declared hash-bound mappings on
  compatible bounded river targets: **VERIFIED** after corrected artifact
  regeneration and independent root/internal EV oracles; GitHub CI pending.
- Semantic validity of the cross-context action mappings: **PENDING**
  independent review. Exact target certificates are conditional on those
  declared mappings and do not establish that the source actions preserve
  intended strategic meaning.
- Simplification-versus-transfer attribution with matched target-fit control:
  **MISSING**.
- Independent two-street PLO4 root evaluation with reach/range drift:
  **UNSUPPORTED** by the present evaluator.
- Economic EV loss inferred from NashConv changes: **NOT APPLICABLE**; these
  metrics are distinct quantities and must not be conflated.

## Reproduction

See the commands in `README.md` under “Exact certification of fitted PLO4
policies” and “Complete transferred-policy certification”. The checked-in
JSON reports are the reproducible bounded evidence; the limitation above is
part of the interpretation, not a claim that the missing experiment passed.
