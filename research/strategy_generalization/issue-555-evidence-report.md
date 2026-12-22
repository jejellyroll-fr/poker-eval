# Issue #555 bounded evidence report

## Numerical status: corrected; local oracle gates passed, remote CI pending

The acting-seat-1 hero/opponent combo-index defect in `solver_profile_rows.py` has been corrected in draft [PR #699](https://github.com/jejellyroll-fr/poker-eval/pull/699). The v1–v4 row/fit reports, fitted-policy certifications, local/cross-context transfers, and complete-policy transfer report were regenerated from the corrected exporter. Independent root reconstruction matches all nine profiles within `3.6e-15` chips, and root/internal-node oracle tests pass locally. On a clean integration candidate, Release CMake built 618 targets and CTest passed all 533 executed tests (2 skipped, 10 disabled). Remote CI remains mostly queued; #555 remains open.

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

Draft [PR #708](https://github.com/jejellyroll-fr/poker-eval/pull/708) now reconstructs the solver-derived blocker-conditioned opponent masses and pairwise continuation/showdown probabilities for the bounded target fixture. It reproduces all 80 reach rows (maximum delta `1.39e-17`) and all 80 conditional action-EV vectors (maximum delta `0.0`). For `5c5d4h2c`, `QcQdJdJh`, and `9h9d7s7h`, node 30 fold mass is `0.2439657584` and node 45 fold mass is `0.3431400112`, with four compatible opponent combos. For `AcAhKcKh`, masses are `0.8400803718` and `0.9370886665`, with one compatible combo.

Four-arm results are inconclusive for blocker feature value on this fixture: the blocker-blind category proxy, nuts-only policy, and full conditional policy change zero decision cells and have identical policy hashes. A separate uniform prior over seven persisted/constructed opponent models gives means of `8.6593497460` chips for the solver reference and `19.1823957625` chips for all three candidate arms. This is a finite constructed-set proxy, not population inference; the population-aware blocker-blind arm remains `UNSUPPORTED_NO_POPULATION_MODEL`. No blocker benefit is inferred from this tie.

### Multi-street composition

The complete-policy certificates and PR #704 fixed-opponent results concern declared river trees. PR #703 provides an abstract two-stage oracle. The local real-card diagnostic exactly enumerates 40 legal rivers for each of 9 compatible PLO4 hand pairs, but uses custom rank-bucket policies and a custom betting adapter. It is not solver-policy evidence. Source inspection found that the native turn solve cannot export a frozen betting policy, while profile certification requires a five-card river board. The report is `PARTIAL_UNSUPPORTED`; no solver-derived turn/river root EV or accepted complexity-versus-loss frontier is claimed. See `composition-audit.md` and the `codex/555-real-turn-river` branch.

### Economic attribution

Draft [PR #705](https://github.com/jejellyroll-fr/poker-eval/pull/705) recomputes policy-dependent root reach for controlled node/combo interventions against the declared frozen opponent. Seat 1 target-fit EV is `18.0257373082`; replacing node 0 only gives `17.5925397013`; replacing node 3 only gives `16.3442497284`; replacing both gives `15.9110521215`. Node losses are `0.4331976069` and `1.6814875798` chips, totaling `2.1146851867`; interaction is zero on this fixture. Node 3 contributes about `79.51%` of the total loss.

The exact combo counterfactuals are: `AcAhKcKh` check→half-pot bet, loss `0.4331976069`; `5c5d4h2c` fold→call, loss `0.9283462773`; `9h9d7s7h` fold→call, loss `0.7531413024`. The report does not separate these losses into causal shares for blocker removal, showdown strength, or opponent reaction.

### Multi-context and opponent robustness

Draft [PR #706](https://github.com/jejellyroll-fr/poker-eval/pull/706) reports three supported existing PLO4 mapping pairs and one unsupported pair with uncovered categories 5 and 7. Source artifacts lack the EV/BR vectors needed for held-out performance claims, so this is not held-out generalization.

Draft [PR #707](https://github.com/jejellyroll-fr/poker-eval/pull/707) covers seven persisted/constructed opponent models and 21 native candidate/model certificates. All 21 certify; maximum Python/native seat-1 EV delta is `5.329070518200751e-15` chips. No ranking reversal occurs in this declared set. Three models are constructed stress policies; no observed-population or all-opponent guarantee is claimed.

### Explanation artifact

Draft [PR #709](https://github.com/jejellyroll-fr/poker-eval/pull/709) publishes deterministic offline JSON with evidence hashes, action probabilities, per-combo conditional EV/reach, blocker-conditioned response mass, controlled root losses, a profitable fixed-opponent deviation, complete-profile NashConv comparison, and a zero-reach branch. Unsupported population and causal claims remain valueless and explicit. Consumer notes name fpdb-3, PreflopAdvisor, and poker-claims-lab; none of those repositories is modified.

## Integrity and uncertainty

The split builder groups declared board/suit-equivalence, tree/range family, and trajectory identifiers; replay tests exercise overlap and incompatible-transfer rejection. Provenance and action mappings are hash-bound, and unsupported transfer coverage is not hidden behind fallback. These controls are only as complete as the metadata in each export: canonical isomorphism classes, duplicate identities, checkpoint ancestry, and trajectory lineage need source-level audit. Finite fixtures do not establish population robustness. Missing-context abstention and unsupported cases must stay visible; do not aggregate only successful candidates.

## Acceptance status

See `acceptance-matrix.md` for the requirement-by-requirement classification. Exact node/combo attribution and blocker-conditioned response reconstruction now exist on one bounded target. Multi-context coverage remains incomplete, the opponent set is finite and partly constructed, and no held-out generalization is established. The solver-derived turn-policy export needed for real-card multi-street composition is still missing. Thus #555 must remain open. No issue closure is proposed by this report.

## Remaining limitations

- No real-model LLM evidence; mock candidate conclusions that depend on corrected exports require review.
- No observed-population blocker prior or broad opponent/population claim from the bounded fixture families.
- Fixed-opponent root EV and complete-profile BR/NashConv are measured for one bounded v4-to-v3 PLO4 case; other target contexts, deterministic baselines and broader source-fit families remain unmeasured.
- Blocker-arm feature policies tie on the current fixture; no blocker feature benefit was observed.
- No solver-derived frozen turn policy, real-card solver-policy composition, or independent turn/river equilibrium-quality certificate.
- Independent terminal hand-ranker, suit/seat metamorphic validation, and broad mutation campaign remain not executed.
