# Issue #555 execution dashboard

Campaign refresh: 2026-12-22. The primary checkout remains untouched and retains its pre-existing dirty/conflicted files. No PR was merged and #555 remains open. Visible review threads on #698–#704 are all resolved. GitHub CI is still heavily queued; local success and queued checks are reported separately.

## Existing PRs

| PR | Current head / base | State and evidence |
|---|---|---|
| [#699](https://github.com/jejellyroll-fr/poker-eval/pull/699) | `7267c30c` / `master` | Numerical correction. Nine profile roots reconstruct within `3.55e-15` chips; malformed/non-finite cases reject. Several remote checks have passed; full matrix remains queued. |
| [#700](https://github.com/jejellyroll-fr/poker-eval/pull/700) | `a4988ad5` / `#699` | Canonical transfer mapping. Mapping covers 20/20 target nodes. Replaced an assertion with explicit runtime validation after Codacy flagged it; Codacy now passes. |
| [#701](https://github.com/jejellyroll-fr/poker-eval/pull/701) | `afadb7e4` / `#699` | Generic fixed-opponent evaluator and exhaustive oracle; six focused tests passed. Remote platform matrix remains queued. |
| [#702](https://github.com/jejellyroll-fr/poker-eval/pull/702) | `dd82241d` / `#704` | #704 was merged into the branch and the PR retargeted to #704. Readiness remains `PARTIAL`; the new reconstruction and ablation are separate follow-ups. Five readiness tests passed; remote CI queued, Codacy passed. |
| [#703](https://github.com/jejellyroll-fr/poker-eval/pull/703) | `9bae1649` / `#699` | Abstract two-stage protocol only. The real-card turn path is still partial/unsupported because the current native/profile interfaces cannot export a frozen turn policy. |
| [#704](https://github.com/jejellyroll-fr/poker-eval/pull/704) | `b3915c6c` / `#700` | Five full-policy certificates and ten seat replacement values. Native and exhaustive compatible-hand traversal agree within `1.5e-14` chips. Target-fit argmax is in-sample. Codacy passed; other workflows remain queued. |
| [#698](https://github.com/jejellyroll-fr/poker-eval/pull/698) | `57dbe49a` / `master` | Scientific documentation. Keep last in merge order so it does not restore obsolete artifacts. Dashboard and acceptance/report refreshes are in progress. |

## New follow-up PRs

| PR | Head / base | Evidence and limits |
|---|---|---|
| [#705](https://github.com/jejellyroll-fr/poker-eval/pull/705) | `aa697452` / `#704` | Exact node/combo interventions and subset/Shapley attribution. Seat 1 EVs: target-fit 18.0257373082; node 0 replaced 17.5925397013; node 3 replaced 16.3442497284; both/transfer 15.9110521215. Interaction is zero. Combo losses: AcAhKcKh 0.4331976069, 5c5d4h2c 0.9283462773, 9h9d7s7h 0.7531413024. Six focused tests pass. No separate causal partition into blocker removal/showdown/opponent response. Draft; CI pending. |
| [#706](https://github.com/jejellyroll-fr/poker-eval/pull/706) | `0efc1b26` / `#704` | Manifest comparison across existing PLO4 transfer contexts. Three mappings supported; one remains unsupported (categories 5 and 7 uncovered). EV/BR vectors are unavailable in source reports, so this is not held-out generalization. Two tests pass. Draft; CI pending. |

## Wave 1 workstreams

| Agent | Owner and dependency | Current result |
|---|---|---|
| 1 — Integration/CI | Clean candidate containing #698–#704; no branch merge | Release CMake build: 618 targets passed. Full CTest: 533/533 executed passed, 2 skipped, 10 disabled. Affected Python: 29 passed; root audit unittest: 7 passed; Ruff and diff check passed. Local ASan/UBSan/Valgrind were not run. Remote CI is queued. |
| 2 — Policy interventions | Local branch `codex/555-policy-interventions` | Integrated into #705. API supports direction-aware node/combo/category replacements and recomputes root EV and policy-dependent reach. |
| 3 — Combo attribution | Local branch `codex/555-combo-attribution` | Integrated into #705. Exact action flips and losses are persisted. A reach-dependent nonzero interaction counterexample is tested separately; current two-node fixture interaction is zero. |
| 4 — Blocker reconstruction | Local branch `codex/555-blocker-reconstruction`; depends on #704 inputs | Exact conditional action masses and pairwise continuation vectors reconstructed. Auditor found stale status text; corrected in commit `2c89d167`, with targeted mass, normalization, and stale-hash mutations. Seven adapter tests passed. |
| 5 — Four-arm blocker ablation | Local branch `codex/555-blocker-ablation`, depends on Agent 4 | Four arms currently tie on this fixture. Population-aware blocker-blind arm remains unsupported without an observed population prior. Agent is preparing a clearly labeled finite constructed-model-set proxy; final independent review pending. |
| 6 — Multi-context | #706 | Three supported pairs and one uncovered mapping. No held-out score claim. |
| 7 — Opponent robustness | Local branch `codex/555-opponent-robustness` | Seven persisted/constructed opponent models show no finite-set ranking reversal. No observed-population or all-opponent claim. Native cross-certification artifact is being added. |
| 8 — Real-card turn–river | Local branch `codex/555-real-turn-river` | Exact custom rank-bucket diagnostic only. Native export accepts a five-card river board for frozen profile certification, while current turn solve cannot export a frozen betting policy. Report status is `PARTIAL_UNSUPPORTED`; not solver-policy evidence. |
| 9 — Strategy explanations | Local branch `codex/555-strategy-explanations` | Deterministic offline JSON bundle, digest verification and consumer notes; three tests pass. Needs integration with current #705 and blocker artifacts before a focused PR. |
| 10 — Adversarial validation | Independent audit of combo and blocker work | No numerical discrepancy in the bounded review. Shared Python exhaustive evaluator is a common-mode risk, reduced but not eliminated by native certification. Full independent hand-ranker, suit/seat metamorphic suite and broad mutation campaign were not executed. One stale blocker status defect was found and corrected. |

## Acceptance and integration status

Verified: corrected numeric reconstruction, bounded PLO4 fixed-opponent evaluation, exact node/combo intervention deltas, blocker-conditioned action mass and pairwise continuations, and local integration tests. Partial: blocker ablation, opponent robustness and deterministic explanation integration. Unsupported or not executed: observed-population blocker prior, held-out contexts, independent hand-ranking oracle, suit/seat metamorphic suite, and solver-derived real-card turn policy. No missing value is silently replaced by zero.

Issue #555 remains **NOT READY FOR CLOSURE**. Existing mandatory acceptance and the new optional research extensions remain distinct. #459 stays deferred. Recommended merge order: #699; #700/#701; #704; #702/#703; focused follow-ups #705 and #706 plus blocker/robustness/explanation follow-ups after review; #698 last. Do not merge automatically.
