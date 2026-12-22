# Composition and economic-loss audit for #555

## Scope

The checked-in exact certificates evaluate complete policies on bounded PLO4
river trees. They establish best-response gaps and NashConv for the declared
tree, ranges, and chance outcomes. The cross-context transfer reports also
certify a transferred complete policy on each compatible target tree. These
are meaningful root-of-the-declared-river-tree comparisons, but they are not
multi-street root EV experiments.

## Numerical status

All EV-based and downstream certification conclusions in this audit are
suspended pending resolution of the conditional action-EV indexing defect
reported in `solver_profile_rows.py`. Historical values below are listed
only as unverified pre-correction artifacts and must not be used as current
scientific findings. Corrected rows and every dependent fit/certificate must
be regenerated before this audit is restored or updated.

## Historical artifact scope (not validated conclusions)

`results/solver-policy-certification-plo4-v3.json` is one versioned report;
it must not be described as containing all seven fitted policies across
versions. The historical audit combined evidence from multiple artifacts.
That aggregation and its NashConv deltas must be rebuilt from corrected rows.

`results/solver-complete-policy-transfer-plo4-v1.json` historically records three
supported cross-context transfers and one unsupported transfer. The supported
policies have complete target-row coverage and are exactly certified on the
target tree. Their transferred-minus-target-reference NashConv changes are
positive (worse): 31.5187, 62.1704, and 87.3346 chips. These results
were previously interpreted as deterioration under target-tree NashConv;
that interpretation is suspended until dependent results are regenerated.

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

- Complete-policy exact certification on bounded PLO4 river trees: **PENDING REVALIDATION**.
- Cross-context mapping and complete target certification on compatible
  bounded river targets: **PENDING REVALIDATION**.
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
