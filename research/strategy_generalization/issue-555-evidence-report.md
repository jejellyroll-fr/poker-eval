# Issue #555 bounded evidence report

## Campaign status: critical review corrections verified locally; remote CI pending

The acting-seat-1 hero/opponent combo-index defect in `solver_profile_rows.py` remains corrected in #699. A later review found a separate blocker-conditioning defect: prior actor action likelihoods were missing from persisted opponent distributions at later nodes. #708 now recomputes all 80 distributions; an independent path-reach traversal reproduces the old 57 mismatches (maximum `0.3298980369`) and matches the corrected distributions within `1e-14`. Review fixes are published through #709. Remote CI is still mostly queued; #555 remains open.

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

Draft [PR #708](https://github.com/jejellyroll-fr/poker-eval/pull/708) reconstructs solver-derived blocker-conditioned opponent masses and pairwise continuations. Its independent reference replays all 80 hero-conditioned distributions using per-combo initial weights, card compatibility and opponent prior path reach. The previous formula mismatched 57/80; maximum absolute error was `0.3298980369`. The corrected output matches within `1e-14`. Node 30 fold probability is `0.2439657584` and node 45 is `0.3431400112` for `5c5d4h2c`, `QcQdJdJh`, and `9h9d7s7h`, each with four compatible opponent combos. For `AcAhKcKh`, these are `0.8400803718` and `0.9370886665`, with one compatible opponent combo. A same-combo-count/same-total-weight swap is rejected by native range-hash verification.

The updated v4 four-arm report retains B as `UNSUPPORTED_NO_POPULATION_MODEL` and separately scores a uniform finite proxy over eight persisted/constructed models. For hero seat 1, the solver mean is `10.3417072917` chips and B/C/D each average `19.5010142026`. B/C/D have identical action cells and policy hashes for hero seat 1; for seat 0, B differs from C and D while C and D tie. Native certification covers A–D for both hero seats (8 profiles); maximum root/BR difference versus exhaustive traversal is `1.42e-14` chips. These are bounded finite-set outcomes, not population estimates.

### Multi-street composition

The complete-policy certificates and PR #704 fixed-opponent results concern declared river trees. PR #703 provides an abstract two-stage oracle; draft #710 adds a tested research export contract. The local real-card diagnostic exactly enumerates 40 legal rivers for each of 9 compatible PLO4 hand pairs, but uses custom rank-bucket policies and a custom betting adapter. It is not solver-policy evidence. Source inspection found that the native turn solve cannot export a frozen betting policy, while profile certification requires a five-card river board. The report remains `PARTIAL_UNSUPPORTED`; no solver-derived turn/river root EV or accepted complexity-versus-loss frontier is claimed. See `composition-audit.md`, #710 and the `codex/555-real-turn-river` branch.

### Economic attribution

Draft [PR #705](https://github.com/jejellyroll-fr/poker-eval/pull/705) recomputes policy-dependent root reach for controlled node/combo interventions against the declared frozen opponent. Seat 1 target-fit EV is `18.0257373082`; replacing node 0 only gives `17.5925397013`; replacing node 3 only gives `16.3442497284`; replacing both gives `15.9110521215`. Node losses are `0.4331976069` and `1.6814875798` chips, totaling `2.1146851867`; interaction is zero on this fixture. Node 3 contributes about `79.51%` of the total loss.

The exact combo counterfactuals are: `AcAhKcKh` check→half-pot bet, loss `0.4331976069`; `5c5d4h2c` fold→call, loss `0.9283462773`; `9h9d7s7h` fold→call, loss `0.7531413024`. The report does not separate these losses into causal shares for blocker removal, showdown strength, or opponent reaction.

### Multi-context and opponent robustness

Draft [PR #706](https://github.com/jejellyroll-fr/poker-eval/pull/706) reports three supported existing PLO4 mapping pairs and one unsupported pair with uncovered categories 5 and 7. Source artifacts lack the EV/BR vectors needed for held-out performance claims, so this is not held-out generalization.

Draft [PR #707](https://github.com/jejellyroll-fr/poker-eval/pull/707) now covers eight opponent models and 24 native candidate/model certificates. All certify; maximum Python/native seat-1 EV delta is `5.329070518200751e-15` chips. The deterministic synthetic `check_call_passive` model creates a ranking reversal: against the frozen target solver, argmax (`18.0257373082`) beats transfer (`15.9110521215`); against passive, transfer (`23.2835820896`) beats target solver (`22.1113119063`) and argmax (`21.7313432836`). Transfer-minus-argmax changes from `-2.1146851867` to `+1.5522388060` chips. A complete-root intervention changing only node 0 reaches the transfer EV; changing only node 3 leaves the argmax EV unchanged. The node-0 action is a 26-chip half-pot wager and leaves one compatible opponent combo (`AcAhKcKh` at node 30); passive calls. This supports a fixed synthetic scenario result, not an observed-population claim.

### Explanation artifact

Draft [PR #709](https://github.com/jejellyroll-fr/poker-eval/pull/709) binds every certificate to the exact candidate and composed policy, verifies evidence bytes at both render APIs, rebuilds claims from source inputs, and derives combo order from verified range metadata. Reach/EV are strategy-specific; the transferred `AcAhKcKh` hand at node 3 has zero reach. The regenerated offline bundle includes the eight-model passive reversal and evidence digests. Consumer notes mention fpdb-3, PreflopAdvisor and poker-claims-lab; none of those repositories is modified.

## Integrity and uncertainty

The split builder groups declared board/suit-equivalence, tree/range family, and trajectory identifiers; replay tests exercise overlap and incompatible-transfer rejection. Provenance and action mappings are hash-bound, and unsupported transfer coverage is not hidden behind fallback. These controls are only as complete as the metadata in each export: canonical isomorphism classes, duplicate identities, checkpoint ancestry, and trajectory lineage need source-level audit. Finite fixtures do not establish population robustness. Missing-context abstention and unsupported cases must stay visible; do not aggregate only successful candidates.

## Acceptance status

See `acceptance-matrix.md` for requirement-by-requirement classification. The 25 review observations across #705–#709 are investigated and all visible threads are resolved. Exact node/combo attribution and corrected blocker-conditioned reconstruction are verified on one bounded target. Multi-context evidence has no strict held-out scores; the opponent set is finite and partly synthetic; no population guarantee exists. The native turn-policy producer is still missing. Thus #555 must remain open. No issue closure is proposed by this report.

## Remaining limitations

- No real-model LLM evidence; mock candidate conclusions that depend on corrected exports require review.
- No observed-population blocker prior or broad opponent/population claim from the bounded fixture families.
- Fixed-opponent root EV and complete-profile BR/NashConv are measured for one bounded v4-to-v3 PLO4 case; other target contexts, deterministic baselines and broader source-fit families remain unmeasured.
- Blocker-arm feature policies tie on the current fixture; no blocker feature benefit was observed.
- No solver-derived frozen turn policy, real-card solver-policy composition, or independent turn/river equilibrium-quality certificate.
- The independent PLO4 ranker and selected suit/card-order/seat metamorphic checks are now in #708. Broader mutation coverage, ASan/UBSan, Valgrind, and strict held-out economic scoring remain not executed.
