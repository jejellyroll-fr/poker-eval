# Issue #555 bounded evidence report

## Numerical status: corrected, final oracle gate pending

The acting-seat-1 hero/opponent combo-index defect in `solver_profile_rows.py` has been corrected in draft [PR #699](https://github.com/jejellyroll-fr/poker-eval/pull/699). The v1–v4 row/fit reports, fitted-policy certifications, local/cross-context transfers, and complete-policy transfer report were regenerated from the corrected exporter. Independent root reconstruction matches all nine profiles within `3.6e-15` chips, and root/internal-node oracle tests pass locally. GitHub CI remains in progress; #555 remains open.

## Baseline and reproducibility

The audit baseline is `master` at `aecbe2a0`, including PRs #692–#697. Pre-correction artifacts exposed row-root discrepancies in all nine profiles; the numerical-correction report in PR #699 records the before/after details. Current values below refer only to regenerated reports.

Primary result artifacts and commands are documented in `README.md` under “Exact certification of fitted PLO4 policies” and “Complete transferred-policy certification”. Candidate replay and split controls can be reproduced with:

```sh
python3 tests/test_strategy_llm_candidate_replay.py
python3 tests/test_strategy_generalization_splits.py
```

The blocker ablation campaign and its reproduction command are in `README.md` under the river blocker ablation section; it currently uses a synthetic reduced normal-form fixture.

## Findings by question

### Deterministic and LLM-proposed rules

The offline typed-candidate replay is deterministic, rejects fabricated features/illegal actions/unsupported contexts and recomputes claims. Any result depending on regenerated solver rows is subject to re-evaluation; no real-model evidence is available.

### Simplification and transfer

Corrected fitted-policy certification reports six of seven fitted policies with higher target-tree NashConv and one with lower NashConv. The three supported complete transfers remain higher than their target references by `+163.5187135`, `+21.3943179`, and `+16.7376015` chips; one transfer remains unsupported. These are exact declared-tree equilibrium-quality results under the declared hash-bound mappings, not fixed-opponent economic EV loss. Independent semantic review of cross-context mappings remains pending. Full values and reproduction commands are in `numerical-correction-report.md`.

PR #700 adds an identically budgeted node-local target-fit versus source-transfer diagnostic on 20 v4→v3 nodes: full coverage, target-fit regret `0`–`1.62994`, transfer regret `0`–`11.85709` chips; transfer regret is higher at 3 nodes and equal at 17. This is diagnostic only and does not participate in held-out selection. PR #704 now composes one policy at a time against the frozen target solver and reports root EV for both seats. In this one-board/range/tree run, target-fit changes EV by `-0.28081832` chips for seat 0 and `+0.47157922` for seat 1. The source-row made-category argmax transfer changes EV by `+3.26691850` and `+6.59721273`, respectively, under both node mappings. These bounded fixed-opponent differences are not NashConv, equilibrium quality, or population transfer.

### Blocker ablation

The four-arm implementation, leakage exclusion checks, reduced-game oracle, uncertainty/coverage handling, and synthetic campaign are present. No supported solver-generated river contexts currently expose the per-combo blocker-conditioned opponent responses and continuation EV needed for a real solver-derived ablation. This requirement remains **MISSING/UNSUPPORTED**; PR #702 records the missing paired candidate policies and held-out opponent-model families without producing numerical claims.

### Multi-street composition

The complete-policy certificates and PR #704 fixed-opponent results concern declared river trees. The repository does not provide an independent two-street PLO4 evaluator that propagates policy-dependent reach and opponent-range drift. No real-card two-street economic EV result or complexity-versus-root-loss frontier is available. PR #703 lists the missing turn-root policy, conditioned legal river chance manifest, joint-card/chance normalization, policy-dependent reach and independent PLO4 root/BR evaluator. See `composition-audit.md`.

## Integrity and uncertainty

The split builder groups declared board/suit-equivalence, tree/range family, and trajectory identifiers; replay tests exercise overlap and incompatible-transfer rejection. Provenance and action mappings are hash-bound, and unsupported transfer coverage is not hidden behind fallback. These controls are only as complete as the metadata in each export: canonical isomorphism classes, duplicate identities, checkpoint ancestry, and trajectory lineage need source-level audit. Finite fixtures do not establish population robustness. Missing-context abstention and unsupported cases must stay visible; do not aggregate only successful candidates.

## Acceptance status

See `acceptance-matrix.md` for the requirement-by-requirement classification. The unresolved mandatory items are solver-derived blocker contexts and bounded independent two-street/root evaluation with policy-dependent reach. Matched target-fit attribution is partial at the node level. Thus #555 must remain open. No issue closure is proposed by this report.

## Remaining limitations

- No real-model LLM evidence; mock candidate conclusions that depend on corrected exports require review.
- No broad opponent/population claim from the bounded fixture families.
- Fixed-opponent root EV is now measured for one bounded v4-to-v3 PLO4 case; other profiles, deterministic baselines and broader source-fit families remain unmeasured.
- No composed root-level turn/river simplification control.
- No solver-derived blocker ablation or independent two-street PLO4 composition.
- Solver-derived blocker ablation and independent two-street PLO4 composition remain outstanding research work.
