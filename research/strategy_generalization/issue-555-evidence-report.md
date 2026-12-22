# Issue #555 bounded evidence report

## Decision

**NO-GO for strategy generalization claims and NOT READY FOR CLOSURE.** This is a negative research result about the evidence available, not an implementation failure. Existing bounded PLO4 experiments show deterioration in several fitted/transferred policies, while the requested matched attribution, solver-derived blocker experiment, and independent multi-street composition remain absent or unsupported.

## Baseline and reproducibility

The audit baseline is `master` at `aecbe2a0`, including PRs #692–#697. The baseline contains nine solver-resolved PLO4 profiles, twelve local transfer pairs, ten pairs with higher held-out than in-domain regret, and four complete-policy transfers (three supported and certified, all worse by target-tree NashConv; one rejected as unsupported). These are bounded artifacts, not population-level evidence.

Primary result artifacts and commands are documented in `README.md` under “Exact certification of fitted PLO4 policies” and “Complete transferred-policy certification”. Candidate replay and split controls can be reproduced with:

```sh
python3 tests/test_strategy_llm_candidate_replay.py
python3 tests/test_strategy_generalization_splits.py
```

The blocker ablation campaign and its reproduction command are in `README.md` under the river blocker ablation section; it currently uses a synthetic reduced normal-form fixture.

## Findings by question

### Deterministic and LLM-proposed rules

The offline typed-candidate replay is deterministic, rejects fabricated features/illegal actions/unsupported contexts and recomputes claims. The recorded mock replay produces **NO-GO** for LLM candidate use on its bounded fixture. It is not evidence about a real model. No real-model run is configured or authorized, and no runtime dependency/default changed.

### Simplification and transfer

The existing exact policy certificates cover the declared PLO4 river trees. Seven fitted policies have greater NashConv than their solver reference (paired increases 0.0177–27.3344 chips). Three supported complete-policy transfers have worse target-tree NashConv by 31.5187, 62.1704, and 87.3346 chips. One additional mapping is rejected for uncovered target categories. NashConv/exploitability changes describe equilibrium quality in the declared tree; they are not fixed-opponent realized EV loss.

The experiments do not include an identically budgeted simplified policy fitted directly on each target. They therefore cannot separate simplification loss from the additional loss caused by transfer, or quantify coverage, action abstraction, distribution, position, and sizing contributions under matched assumptions.

### Blocker ablation

The four-arm implementation, leakage exclusion checks, reduced-game oracle, uncertainty/coverage handling, and synthetic campaign are present. No supported solver-generated river contexts currently expose the per-combo blocker-conditioned opponent responses and continuation EV needed for a real solver-derived ablation. This requirement remains **MISSING/UNSUPPORTED**.

### Multi-street composition

The current complete-policy certificates are root-of-the-declared-river-tree results. The repository does not provide an independent two-street PLO4 evaluator that propagates policy-dependent reach and opponent-range drift. No real-card two-street economic EV result or complexity-versus-root-loss frontier is available. See `composition-audit.md`.

## Integrity and uncertainty

The split builder groups declared board/suit-equivalence, tree/range family, and trajectory identifiers; replay tests exercise overlap and incompatible-transfer rejection. Provenance and action mappings are hash-bound, and unsupported transfer coverage is not hidden behind fallback. These controls are only as complete as the metadata in each export: canonical isomorphism classes, duplicate identities, checkpoint ancestry, and trajectory lineage need source-level audit. Finite fixtures do not establish population robustness. Missing-context abstention and unsupported cases must stay visible; do not aggregate only successful candidates.

## Acceptance status

See `acceptance-matrix.md` for the requirement-by-requirement classification. The unresolved mandatory items are solver-derived blocker contexts, matched target-fit/source-transfer attribution, and bounded independent two-street/root evaluation with policy-dependent reach. Thus #555 must remain open. No issue closure is proposed by this report.

## Limitations

- No real-model LLM evidence; the NO-GO is based on offline mock proposals and bounded deterministic evaluation.
- No broad opponent/population claim from the bounded fixture families.
- No fixed-opponent economic EV attribution for the reported NashConv differences.
- No matched target-fit simplification control.
- No solver-derived blocker ablation or independent two-street PLO4 composition.
- CI diagnosis is pending independent verification in `execution-dashboard.md`.
