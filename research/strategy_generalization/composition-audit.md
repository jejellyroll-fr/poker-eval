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

## Review correction snapshot — 2026-12-22

The PR review pass found a blocker-conditioned range defect that was not
covered by the earlier reach/EV summary. Reconstruction and the public
conditional API now share the exact weighted-range identity check, and the
opponent's own earlier action probabilities are included at later nodes. An
independent traversal checks all 80 conditioned distributions. Omitting prior
actor reach reproduces 57 mismatches, with maximum error `0.3298980369`; the
corrected values agree within `1e-14`. Earlier later-node blocker claims are
superseded by the corrected #708 artifact.

The synthetic passive opponent in #707 creates a bounded ranking reversal.
Target category argmax exceeds transfer against the frozen target solver by
`2.1146851867` chips; transfer exceeds argmax against `check_call_passive` by
`1.5522388060` chips. Replacing only node 0 at the complete root reproduces
the transfer value against passive; replacing node 3 leaves the argmax value
unchanged. The node-0 action is a 26-chip half-pot wager and leaves one
compatible opponent combo. This is a fixed synthetic scenario, not observed
population evidence.

PR #706 still reports three supported pairs and one unsupported pair, but does
not establish held-out performance. The seven-context split manifest is
retrospective: checkpoint ancestry is missing and it contains no held-out
candidate scores. The PLO4 turn export contract is a tested interface
prototype only; native solver policies are still not emitted.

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
- Certificate identity for cross-context mappings: **VERIFIED** against target
  tree, candidate policy and ordered ranges in #706. Strategic meaning of each
  declared action mapping remains **INCONCLUSIVE** and does not imply held-out
  generalization.
- Simplification-versus-transfer attribution with matched target-fit control:
  **MISSING**.
- Independent two-street PLO4 root evaluation with reach/range drift:
  **UNSUPPORTED** by the present evaluator; a contract prototype now identifies
  the missing native turn-policy producer and tree/reach plumbing.
- Economic EV loss inferred from NashConv changes: **NOT APPLICABLE**; these
  metrics are distinct quantities and must not be conflated.

## Reproduction

See the commands in `README.md` under “Exact certification of fitted PLO4
policies” and “Complete transferred-policy certification”. The checked-in
JSON reports are the reproducible bounded evidence; the limitation above is
part of the interpretation, not a claim that the missing experiment passed.
