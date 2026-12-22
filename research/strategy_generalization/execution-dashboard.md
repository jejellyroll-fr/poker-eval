# Issue #555 execution dashboard

Campaign refresh: 2026-12-22. The primary checkout remains untouched and retains its pre-existing dirty/conflicted files. No PR was merged and #555 remains open. Visible review threads on #698–#704 are resolved. GitHub CI is still heavily queued; local success and queued checks are reported separately.

## Existing PRs

| PR | Current head / base | State and evidence |
|---|---|---|
| [#699](https://github.com/jejellyroll-fr/poker-eval/pull/699) | `7267c30c` / `master` | Numerical correction. Nine profile roots reconstruct within `3.55e-15` chips; malformed/non-finite cases reject. Several remote checks passed; full matrix remains queued. |
| [#700](https://github.com/jejellyroll-fr/poker-eval/pull/700) | `a4988ad5` / `#699` | Canonical transfer mapping covers 20/20 target nodes. Replaced an assertion with explicit runtime validation after Codacy flagged it; Codacy passes. |
| [#701](https://github.com/jejellyroll-fr/poker-eval/pull/701) | `afadb7e4` / `#699` | Generic fixed-opponent evaluator and exhaustive oracle; six focused tests passed. Remote platform matrix remains queued. |
| [#702](https://github.com/jejellyroll-fr/poker-eval/pull/702) | `dd82241d` / `#704` | #704 merged into the branch; PR retargeted to #704. Readiness remains `PARTIAL`; new reconstruction/ablation is in #708. Five readiness tests passed; remote CI queued, Codacy passed. |
| [#703](https://github.com/jejellyroll-fr/poker-eval/pull/703) | `9bae1649` / `#699` | Abstract two-stage protocol only. Native turn solve cannot export a frozen betting policy; the real-card experiment remains partial/unsupported. |
| [#704](https://github.com/jejellyroll-fr/poker-eval/pull/704) | `b3915c6c` / `#700` | Five full-policy certificates and ten seat replacement values. Native and exhaustive compatible-hand traversal agree within `1.5e-14` chips. Target-fit argmax is in-sample. Codacy passed; other workflows remain queued. |
| [#698](https://github.com/jejellyroll-fr/poker-eval/pull/698) | current branch / `master` | Scientific documentation and current execution dashboard. Keep last in merge order so it does not restore obsolete artifacts. |

## New follow-up PRs

| PR | Current head / base | Evidence and limits |
|---|---|---|
| [#705](https://github.com/jejellyroll-fr/poker-eval/pull/705) | `aa697452` / `#704` | Exact node/combo interventions and subset/Shapley attribution. Seat 1 EVs: target-fit 18.0257373082; node 0 replaced 17.5925397013; node 3 replaced 16.3442497284; both/transfer 15.9110521215. Interaction is zero. Combo losses: AcAhKcKh 0.4331976069, 5c5d4h2c 0.9283462773, 9h9d7s7h 0.7531413024. Six focused tests pass. No separate causal partition into blocker removal/showdown/opponent response. Draft; CI pending. |
| [#706](https://github.com/jejellyroll-fr/poker-eval/pull/706) | `0efc1b26` / `#704` | Manifest comparison across existing PLO4 transfer contexts. Three mappings supported; one remains unsupported (categories 5 and 7 uncovered). EV/BR vectors are unavailable in source reports, so this is not held-out generalization. Two tests pass. Draft; CI pending. |
| [#707](https://github.com/jejellyroll-fr/poker-eval/pull/707) | `2c3aa751` / `#704` | Seven persisted/constructed opponent models and 21 native candidate/model certificates. All 21 certified; maximum Python/native seat-1 EV delta `5.33e-15` chips. Finite-set ranking has no reversal; no population or all-opponent claim. Three tests pass. Codacy rerun is in progress after constraining the native executable invocation. |
| [#708](https://github.com/jejellyroll-fr/poker-eval/pull/708) | `b6998c53` / `#707` | Exact blocker-conditioned action mass and pairwise continuations. 80/80 reach rows match within `1.39e-17`; 80/80 conditional EV vectors match exactly. Four arms tie on action cells and policy hash. Uniform seven-model means are 8.6593497460 chips for solver and 19.1823957625 for B/C/D; B remains `UNSUPPORTED_NO_POPULATION_MODEL`, with a separate constructed finite-set proxy and no population inference. Twelve tests pass. |
| [#709](https://github.com/jejellyroll-fr/poker-eval/pull/709) | `9837ad97` / `#708` | Deterministic offline explanation bundle with evidence digests, node/combo actions, action EV/reach, blocker masses, profitable fixed-opponent deviation, complete-profile NashConv tradeoff, and unreachable branch example. Four tests pass. Draft; CI queued. |

## Wave 1 workstreams

| Agent | Ownership | Current result |
|---|---|---|
| 1 — Integration/CI | Clean candidate containing #698–#704 | Release CMake build: 618 targets passed. Full CTest: 533/533 executed passed, 2 skipped, 10 disabled. Affected Python: 29 passed; root audit unittest: 7 passed; Ruff/diff check passed. Local ASan/UBSan/Valgrind not run. Remote CI is queued. |
| 2 — Policy interventions | Local branch `codex/555-policy-interventions` | Integrated into #705. Direction-aware node/combo/category replacements and recomputed root EV/reach. |
| 3 — Combo attribution | Local branch `codex/555-combo-attribution` | Integrated into #705. Action flips and losses are persisted. A separate reach-dependent nonzero interaction counterexample is tested; this fixture's two-node interaction is zero. |
| 4 — Blocker reconstruction | Commit `2c89d167`, included in #708 | Reconstructed conditional action mass and per-pair continuation/showdown values. Corrected stale unsupported labels; added joint-mass, normalization and stale-hash mutations. Seven adapter tests passed. |
| 5 — Four-arm blocker ablation | Commit `505c01c8`, included in #708 | B remains unsupported as a population-aware policy. A separate 1/7 prior over seven declared constructed/persisted models is explicit. C/D change zero decision cells versus B and tie on the fixture. |
| 6 — Multi-context | #706 | Three supported pairs and one uncovered mapping. No held-out score claim. |
| 7 — Opponent robustness | #707 | Seven model documents and 21 native certificates; all pass. Constructed stress models are not observed population samples. |
| 8 — Real-card turn–river | Local branch `codex/555-real-turn-river`, commit `e80ef777` | Exact rank-bucket/custom betting diagnostic only. The native turn solve cannot export a frozen betting policy, while certification expects a five-card river board. Report is `PARTIAL_UNSUPPORTED`; not solver-policy evidence. |
| 9 — Strategy explanations | #709 | Deterministic offline JSON bundle, digest verification and consumer notes. Four tests pass. No external integrations or LLM dependency. |
| 10 — Adversarial validation | Independent audit | No numerical discrepancy in bounded combo/blocker review. Shared Python exhaustive evaluator remains a common-mode risk, reduced but not eliminated by native certification. Full independent hand-ranker, suit/seat metamorphic suite and broad mutation campaign were not executed. The stale blocker status defect was found and corrected. |

## Acceptance and integration status

Verified: corrected numeric reconstruction, bounded PLO4 fixed-opponent evaluation, exact node/combo intervention deltas, blocker-conditioned action mass and pairwise continuations, finite-set robustness certificates, and local integration tests. Partial: blocker ablation and explanation integration. Unsupported or not executed: observed-population blocker prior, held-out contexts, independent hand-ranking oracle, suit/seat metamorphic suite, and solver-derived real-card turn policy. No missing value is silently replaced by zero.

Issue #555 remains **NOT READY FOR CLOSURE**. Original mandatory criteria and optional research extensions remain distinct. #459 stays deferred. Recommended merge order: #699; #700/#701; #704; #702/#703; #705/#706/#707; #708; #709; #698 last. Do not merge automatically.
