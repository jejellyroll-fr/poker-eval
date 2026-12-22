# Issue #555 acceptance traceability

Audit baseline: `origin/master` at `aecbe2a0` (PRs #692–#697 included).
Statuses describe evidence present on that baseline, not a closure recommendation.

| Requirement | Status | Implementation and evidence | Limitation / remaining work |
|---|---|---|---|
| Reproducible dataset and split manifests; leakage and isomorphism negative tests | PARTIAL | `splits.py`; `tests/test_strategy_generalization_splits.py` (15 tests); campaign manifests hash contexts/rows and group shared board-isomorphism, tree, range, and trajectory IDs. | Split machinery has negative checks, but a single fixture/test suite cannot prove that all exported solver rows have correctly assigned family/trajectory provenance. Audit each source manifest against export lineage before closure. |
| Two deterministic baselines and an integer scorecard on supported held-out fixtures | VERIFIED | `candidate_replay.py`, `compare_scorecard_fixture.py`, `tests/test_strategy_llm_candidate_replay.py`; recorded deterministic baseline comparisons and scorecard results. Solver-derived profile rows and policy certification are in `solver_profile_rows.py` and `solver_policy_certification.py`. | The oldest comparison is a small synthetic four-row fixture. Solver-profile evidence improves applicability but remains bounded to declared trees. |
| Optional LLM adapter with replay/mock in CI and documented real-model experiment if available | PARTIAL | `llm_candidate_replay.py`, `fixtures/llm-proposals-replay-v1.json`, result JSON and 13 replay tests. Ten recorded mock runs, metadata and offline deterministic evaluation; README states no model client. | No real-model run or live-model evidence. Optional run is described as absent rather than a reproducible configured experiment. Keep this explicit; do not treat mock replay as model efficacy evidence. |
| Independent verifier rejects false numerical claims and invalid candidates; no model certificate accepted | VERIFIED | Replay recomputes metrics and flags false/unsupported claims; tests cover fabricated feature, illegal action, context mismatch, contradictory predicates, unbounded programs, provenance mismatch and malformed candidates. | Verifier is independent of proposal claims, but depends on supplied fixture rows and deterministic evaluator correctness. No claim of full-tree certificate is made. |
| Explicit in-domain/OOD reporting, uncertainty/coverage, reject incompatible transfers | VERIFIED (DECLARED MAPPINGS) | `cross_context_transfer.py`, transfer fixtures/results, `solver_complete_policy_transfer.py`; exact context hashes and explicit action mappings; transfer tests include unsupported/uncovered cases. | OOD labels and limited grouped uncertainty are scoped to finite fixtures; not population estimates. Independent semantic review of cross-context mappings remains pending. |
| At least one bounded same-game source/simplified BR comparison; absent evaluator marked unsupported | VERIFIED (BOUNDED) | Corrected v1–v3 fitted-policy reports were regenerated and independently row-root checked; 7 profiles certified on declared trees. | Six fitted profiles have greater NashConv and one is lower. This is equilibrium quality, not fixed-opponent EV loss. Independent internal-node oracle is included in #699. The v3 certification JSON contains two v3 profiles, not all seven across v1–v3. |
| Publish results and GO/NO-GO for LLM candidates, including negative results; no runtime/default change | VERIFIED | `results/llm-proposals-replay-v1.json` and README record NO-GO; module is offline research only. | NO-GO conclusion is based on mock proposals and one bounded fixture; no real-model evidence. |
| Nine solver-resolved PLO4 profiles / explicit transfer conclusions in latest work | PARTIAL | #692–#697 add v2/v3 target profiles, cross-fixture transfer pairs, complete target-policy certificates and v4 source export. Corrected row reports match all nine root values; local transfer has ten increased-regret cases, and complete transfer has three supported policies with higher target-tree NashConv plus one unsupported case. | Semantic review of cross-context mappings remains pending. Evidence does not establish general population transfer. |
| River blocker ablation using solver-generated PLO4 contexts | MISSING | `river_blocker_ablation.py` has four matched arms, explicit feature exclusion, exact declared-game metrics and rational-oracle tests. | The fixture is synthetic/rank-shifted; no supported solver-generated river contexts. This mandatory additional requirement is unresolved. |
| Matched target simplification versus source transfer, with loss attribution | PARTIAL | Draft PR #700 adds same-tree target-fit versus source-transfer diagnostics across 20 v4→v3 matched river nodes, same one-feature rule family, matched per-node predicates, target rows and explicit identity mapping. | Node-local only: no composed/root comparison or complete four-arm attribution across position/sizing/range distribution. Cannot infer root economic EV or NashConv from the local deltas. |
| Independent two-street/root-level composition and complexity/economic-loss frontier | MISSING | README references #610/#558 capabilities and clearly disclaims full multi-street/root-level conclusions. | No bounded real-card two-street composed evaluation or Pareto frontier connecting local simplification loss to policy-dependent root loss. Do not duplicate #610 engine. |

## Integrity audit

- **Suit isomorphism:** split groups join cases sharing declared `board_isomorphism_class`; context hashes are checked against conflicting classes. The protection depends on correct, canonical class provenance in exports.
- **Duplicate observations:** repeated row hashes are grouped; the transfer/profile layers reject duplicate identities in tested cases. Must ensure all source rows are in the manifest and deduplicated at the canonical export boundary.
- **Training/test separation:** split builder groups related cases transitively; replay fixture separates training from held-out rows. LLM replay evaluates held-out rows and training-selected constant baseline. Evidence is fixture-level.
- **Trajectory overlap:** trajectory IDs are split-protected. Correctness depends on complete and accurate IDs; checkpoint siblings omitted from metadata could still leak.
- **Provenance:** source row/context hashes, candidate hashes, solver manifests, and mapped-context hashes are present. Audited latest PR changes add profiles/exports; no evidence here of a cryptographic external attestation beyond committed artifacts.
- **Action mappings:** transfers require explicit hash-bound mappings and legal-action compatibility; unsupported contexts are rejected. Mappings are fixture-specific.
- **Numerical verification:** mock claims are recomputed by deterministic evaluator; exact PLO4 certification is bounded to supported tree/range inputs. Candidate-supplied certificates are not accepted.

## Numerical correctness update

The acting-seat-1 exporter passed opponent-relative indices where `node_value` expects hero-relative indices. The original implementation fails the unequal-range seat-1 regression. After correction, v1–v4 rows, fits and dependent certificates/transfers were regenerated. Root reconstruction matches all nine profiles within `3.6e-15` chips; the root and internal-node independent oracle tests pass in draft #699. Numerical values are recorded in that PR's `numerical-correction-report.md`.

## Commands run

```sh
python3 tests/test_strategy_llm_candidate_replay.py
python3 tests/test_strategy_generalization_splits.py
```

Both passed (13 and 15 tests respectively). The broader #555 test/CI matrix was not run as part of this acceptance audit.
