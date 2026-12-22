# Issue #555 bounded evidence report

## Numerical status: conclusions suspended

**Do not use the numerical findings below as scientific conclusions until the conditional action-EV defect is fixed and all affected artifacts are regenerated.** A suspected hero/opponent combo-index swap in `solver_profile_rows.py` can invalidate exported rows and downstream fits. The reported historical values are retained only as pre-correction reproduction targets. This report must be updated after independent verification. #555 remains open.

## Baseline and reproducibility

The audit baseline is `master` at `aecbe2a0`, including PRs #692–#697. The baseline artifacts report nine solver-resolved PLO4 profiles, twelve local transfer pairs, ten pairs with higher held-out than in-domain regret, and four complete-policy transfers. These are pre-correction values and are suspended pending regeneration; they are not current conclusions.

Primary result artifacts and commands are documented in `README.md` under “Exact certification of fitted PLO4 policies” and “Complete transferred-policy certification”. Candidate replay and split controls can be reproduced with:

```sh
python3 tests/test_strategy_llm_candidate_replay.py
python3 tests/test_strategy_generalization_splits.py
```

The blocker ablation campaign and its reproduction command are in `README.md` under the river blocker ablation section; it currently uses a synthetic reduced normal-form fixture.

## Findings by question

### Deterministic and LLM-proposed rules

The offline typed-candidate replay is deterministic, rejects fabricated features/illegal actions/unsupported contexts and recomputes claims. Its recorded mock result must be re-evaluated if underlying exported rows depend on the defective values. It is not evidence about a real model. No real-model run is configured or authorized.

### Simplification and transfer

The previous audit quoted fitted and transferred policy discrepancies, but those numerical conclusions are withdrawn pending correction. Per-version exports and dependent certification artifacts must be regenerated from corrected conditional EV rows before they can be interpreted. Even after correction, NashConv/exploitability and fixed-opponent realized EV must remain distinct metrics.

The experiments do not include an identically budgeted simplified policy fitted directly on each target. They therefore cannot separate simplification loss from the additional loss caused by transfer, or quantify coverage, action abstraction, distribution, position, and sizing contributions under matched assumptions.

### Blocker ablation

The four-arm implementation, leakage exclusion checks, reduced-game oracle, uncertainty/coverage handling, and synthetic campaign are present. No supported solver-generated river contexts currently expose the per-combo blocker-conditioned opponent responses and continuation EV needed for a real solver-derived ablation. This requirement remains **MISSING/UNSUPPORTED**.

### Multi-street composition

The current complete-policy certificates are root-of-the-declared-river-tree results. The repository does not provide an independent two-street PLO4 evaluator that propagates policy-dependent reach and opponent-range drift. No real-card two-street economic EV result or complexity-versus-root-loss frontier is available. See `composition-audit.md`.

## Integrity and uncertainty

The split builder groups declared board/suit-equivalence, tree/range family, and trajectory identifiers; replay tests exercise overlap and incompatible-transfer rejection. Provenance and action mappings are hash-bound, and unsupported transfer coverage is not hidden behind fallback. These controls are only as complete as the metadata in each export: canonical isomorphism classes, duplicate identities, checkpoint ancestry, and trajectory lineage need source-level audit. Finite fixtures do not establish population robustness. Missing-context abstention and unsupported cases must stay visible; do not aggregate only successful candidates.

## Acceptance status

See `acceptance-matrix.md` for the requirement-by-requirement classification. The unresolved mandatory items are solver-derived blocker contexts, matched target-fit/source-transfer attribution, and bounded independent two-street/root evaluation with policy-dependent reach. Thus #555 must remain open. No issue closure is proposed by this report.

## Remaining limitations after numerical remediation

- No real-model LLM evidence; existing mock results require review against corrected rows.
- No broad opponent/population claim from the bounded fixture families.
- No fixed-opponent economic EV attribution.
- No matched target-fit simplification control.
- No solver-derived blocker ablation or independent two-street PLO4 composition.
- Matched target-fit simplification control, solver-derived blocker ablation, and independent two-street PLO4 composition remain outstanding research work.
