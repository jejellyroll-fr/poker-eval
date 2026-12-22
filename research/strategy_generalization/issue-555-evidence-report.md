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

PR #700 adds an identically budgeted node-local target-fit versus source-transfer diagnostic on 20 v4→v3 nodes: full coverage, target-fit regret `0`–`1.62994`, transfer regret `0`–`11.85709` chips; transfer regret is higher at 3 nodes and equal at 17. This is an in-sample diagnostic and does not participate in held-out selection.

PR #704 adds the missing target-fitted weighted made-category argmax control using the same candidate generator and tie-breaking rule as source transfer. Its target rows are used for fitting and evaluation, so it is explicitly an in-sample diagnostic, not independent generalization evidence. For one target board/range/tree, the ten one-seat fixed-opponent EVs (each policy replaces one seat while the other remains the target solver) are:

| Policy | Seat 0 EV | Seat 1 EV |
|---|---:|---:|
| Target solver | 42.6861606110 | 9.3138393890 |
| Target mixed fit | 42.4053422896 | 9.7854186106 |
| Target category argmax | 45.9530791099 | 18.0257373082 |
| Identity source transfer | 45.9530791099 | 15.9110521215 |
| Certified source transfer | 45.9530791099 | 15.9110521215 |

These are separate one-seat compositions; they must not be joined into one profile. The matched category-argmax decomposition (`target solver − target argmax`, `target argmax − source transfer`, and their sum) is seat 0: `-3.2669184989`, `0`, `-3.2669184989` chips; seat 1: `-8.7118979192`, `+2.1146851867`, `-6.5972127326` chips. The previously reported mixed-fit-to-transfer deltas (`-3.54773682`, `-6.12563351`) compare different heuristic families and are cross-family differences, not additional transfer loss within the category-argmax family.

The five complete profiles have separate exact best-response certificates. Target solver root EV `[42.6861606110, 9.3138393890]`, BR `[45.9530791099, 18.0257373082]`, gaps `[3.2669184989, 8.7118979192]`, NashConv `11.9788164181`, exploitability `5.9894082091`; target mixed fit root `[41.7764461217, 10.2235538783]`, BR `[47.2987849780, 18.9213322000]`, gaps `[5.5223388563, 8.6977783217]`, NashConv `14.2201171780`, exploitability `7.1100585890`; target category argmax root `[30.2686567164, 21.7313432836]`, BR `[52.0000000000, 25.6119402985]`, gaps `[21.7313432836, 3.8805970149]`, NashConv `25.6119402985`, exploitability `12.8059701493`; identity and certified transfer each root `[30.2686567164, 21.7313432836]`, BR `[59.7611940299, 25.6119402985]`, gaps `[29.4925373134, 3.8805970149]`, NashConv `33.3731343284`, exploitability `16.6865671642`. A separate exhaustive compatible-hand best-response traversal matches native certification within `1.5e-14` chips. The target argmax happens to attain exact BR against the frozen target opponent for each seat on this bounded fixture; this is fixture-specific and is not a general property of category argmax.

Complete transfer artifacts were regenerated with the canonical #700 resolver. The v4-profile0→v3-profile1 certified policy hash is `sha256:c91600ea453419b36c5089f9cf2c59549f0d9f2f0f5957c32ba751c284f02bec`; its complete-profile NashConv remains `33.3731343284` chips. This removes reliance on the earlier pre-refactor certificate. Identity and certified mappings differ locally at node 15, but that node has zero reach in this composition. These bounded fixed-opponent EVs are not NashConv, equilibrium quality, or population transfer.

### Blocker ablation

The four-arm implementation, leakage exclusion checks, reduced-game oracle, uncertainty/coverage handling, and synthetic campaign are present. No supported solver-generated river contexts currently expose the per-combo blocker-conditioned opponent responses and continuation EV needed for a real solver-derived ablation. This requirement remains **MISSING/UNSUPPORTED**; PR #702 records the missing paired candidate policies and held-out opponent-model families without producing numerical claims.

### Multi-street composition

The complete-policy certificates and PR #704 fixed-opponent results concern declared river trees. The repository does not provide an independent two-street PLO4 evaluator that propagates policy-dependent reach and opponent-range drift. No real-card two-street economic EV result or complexity-versus-root-loss frontier is available. PR #703 lists the missing turn-root policy, conditioned legal river chance manifest, joint-card/chance normalization, policy-dependent reach and independent PLO4 root/BR evaluator. See `composition-audit.md`.

## Integrity and uncertainty

The split builder groups declared board/suit-equivalence, tree/range family, and trajectory identifiers; replay tests exercise overlap and incompatible-transfer rejection. Provenance and action mappings are hash-bound, and unsupported transfer coverage is not hidden behind fallback. These controls are only as complete as the metadata in each export: canonical isomorphism classes, duplicate identities, checkpoint ancestry, and trajectory lineage need source-level audit. Finite fixtures do not establish population robustness. Missing-context abstention and unsupported cases must stay visible; do not aggregate only successful candidates.

## Acceptance status

See `acceptance-matrix.md` for the requirement-by-requirement classification. Matched fixed-opponent attribution is now complete for five policy arms on one bounded target, but generalization across compatible source/target pairs, deterministic baselines, broader source-fit families, and held-out contexts remains outstanding. The unresolved mandatory items include solver-derived blocker contexts and bounded independent two-street/root evaluation with policy-dependent reach. Thus #555 must remain open. No issue closure is proposed by this report.

## Remaining limitations

- No real-model LLM evidence; mock candidate conclusions that depend on corrected exports require review.
- No broad opponent/population claim from the bounded fixture families.
- Fixed-opponent root EV and complete-profile BR/NashConv are measured for one bounded v4-to-v3 PLO4 case; other target contexts, deterministic baselines and broader source-fit families remain unmeasured.
- No composed root-level turn/river simplification control.
- No solver-derived blocker ablation or independent two-street PLO4 composition.
- Solver-derived blocker ablation and independent two-street PLO4 composition remain outstanding research work.
