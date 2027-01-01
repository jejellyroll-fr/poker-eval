# Composed multi-street strategy protocols (#610)

Issue #610 defines an offline protocol-composition layer over the existing
typed strategy rules and context contracts. It lives in
`research/strategy_protocols/`; it does not add a second solver or rule engine.

## Contract

`pe-strategy-protocol/v1` references complete `pe-strategy-rules/v1` bundles by
canonical SHA-256. Stages carry complete decision contexts, allowed
public/private feature names, canonical action mappings, ordered precedence
rules, fallback (`source_policy`, `action`, or `abstain`) and stage transitions.
Validation fails closed on hidden opponent information, future-card features,
mismatched trees, stale rules, illegal action mappings, duplicate contexts,
board removal, multiway seats and unsupported variants (PLO5/PLO6 gated).

## Evaluation

The exact two-street oracle is an independent abstract three-rank game with
ante 1, bet sizes 1 and 2, exact six-deal enumeration, joint reach, range
updates, zero-reach reporting and frozen-continuation local losses. The report
separates full root loss from a naive sum of frozen local losses and includes
matched ablations (`reference`, `first_street_only`, `all_supported_streets`).
PLO4 two-street root evaluation is explicitly reported as `unsupported` with no
numeric EV claim.

`verify_pareto_report` checks the deterministic complexity/EV report, its
four-deal train and two-deal held-out split, and its canonical manifest. These
bounded fixture results are not population, human learning or cognitive
effectiveness evidence. See `research/strategy_protocols/README.md` for the
CLI and schemas.
