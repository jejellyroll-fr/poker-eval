# Issue #555 execution dashboard

Campaign refresh: 2026-12-22. The primary checkout remains untouched and retains its pre-existing dirty/conflicted files. No PR was merged and #555 remains open. All visible review threads on #698–#709 are resolved after regression tests and branch updates; #710 is a new draft with no review threads yet. GitHub CI is still heavily queued; local success and queued checks are reported separately.

## Existing PRs

| PR | Current head / base | State and evidence |
|---|---|---|
| [#699](https://github.com/jejellyroll-fr/poker-eval/pull/699) | `7267c30c` / `master` | Numerical correction. Nine profile roots reconstruct within `3.55e-15` chips; malformed/non-finite cases reject. Several remote checks passed; full matrix remains queued. |
| [#700](https://github.com/jejellyroll-fr/poker-eval/pull/700) | `a4988ad5` / `#699` | Canonical transfer mapping covers 20/20 target nodes. Replaced an assertion with explicit runtime validation after Codacy flagged it; Codacy passes. |
| [#701](https://github.com/jejellyroll-fr/poker-eval/pull/701) | `afadb7e4` / `#699` | Generic fixed-opponent evaluator and exhaustive oracle; six focused tests passed. Remote platform matrix remains queued. |
| [#702](https://github.com/jejellyroll-fr/poker-eval/pull/702) | `dd82241d` / `#704` | #704 merged into the branch; PR retargeted to #704. Readiness remains `PARTIAL`; new reconstruction/ablation is in #708. Five readiness tests passed; remote CI queued, Codacy passed. |
| [#703](https://github.com/jejellyroll-fr/poker-eval/pull/703) | `9bae1649` / `#699` | Abstract two-stage protocol. A tested research contract follow-up is #710; native turn solve still cannot export frozen strategy probabilities. |
| [#704](https://github.com/jejellyroll-fr/poker-eval/pull/704) | `b3915c6c` / `#700` | Five full-policy certificates and ten seat replacement values. Native and exhaustive compatible-hand traversal agree within `1.5e-14` chips. Target-fit argmax is in-sample. Codacy passed; other workflows remain queued. |
| [#698](https://github.com/jejellyroll-fr/poker-eval/pull/698) | current branch / `master` | Scientific documentation and current execution dashboard. Keep last in merge order so it does not restore obsolete artifacts. |

## New follow-up PRs

| PR | Current head / base | Evidence and limits |
|---|---|---|
| [#705](https://github.com/jejellyroll-fr/poker-eval/pull/705) | `8ca97e31` / `#704` | Exact node/combo interventions. Selector-only calls now isolate requested nodes; supplied ranges are checked against ordered native range hashes; edits are marked `declared`; reverse-direction EV labels identify the actual baseline. Original fixture EVs and zero node interaction are unchanged. Nine tests pass. All review threads resolved. |
| [#706](https://github.com/jejellyroll-fr/poker-eval/pull/706) | `18ebf4bd` / `#704` | Transfer delta explicitly means candidate minus target solver. Target-only baseline stays available for an unsupported transfer. Certificates bind target tree, candidate hash, ordered ranges and exact scope. Ten tests pass. The three supported pairs remain descriptive cross-context transfers, not held-out results; one transfer stays unsupported (categories 5 and 7). All review threads resolved. |
| [#707](https://github.com/jejellyroll-fr/poker-eval/pull/707) | `5d2a03d3` / `#704` | Eight opponent models, including synthetic `check_call_passive`; 24 native candidate/model certificates. Ranking reversals are pairwise and symmetric. Max native/Python EV delta `5.33e-15` chips. Against passive: target solver 22.1113119063, category argmax 21.7313432836, transfer 23.2835820896. All review threads resolved; no population or all-opponent claim. |
| [#708](https://github.com/jejellyroll-fr/poker-eval/pull/708) | `d2ce87ab` / `#707` | Corrected prior-action reach in all 80 conditioned distributions. Independent reconstruction reproduces the old 57/80 discrepancies and max error `0.3298980369`; corrected distributions match within `1e-14`. Same-count/same-sum weight changes now reject. Seat-one showdown perspective fixed. A–D native certificates cover both hero seats (8 profiles), max native/exhaustive delta `1.42e-14`. V4 finite proxy includes eight models; B remains `UNSUPPORTED_NO_POPULATION_MODEL`. All review threads resolved. |
| [#709](https://github.com/jejellyroll-fr/poker-eval/pull/709) | `0c8ce75d` / `#708` | Deterministic bundle is bound to exact policy certificates and evidence inputs. Reach is policy-specific; transferred `AcAhKcKh` at node 3 is unreachable. Includes the passive-opponent ranking reversal and +1.5522388060-chip root intervention. Six focused tests pass; all review threads resolved. |
| [#710](https://github.com/jejellyroll-fr/poker-eval/pull/710) | `57f6181d` / `#703` | Draft research-only PLO4 turn export contract. Seven contract tests pass. It rejects incomplete or stale export records but does not emit a solver policy or claim turn–river EV; native producer and two-street reach plumbing remain missing. |

## Wave 1 workstreams

| Agent | Ownership | Current result |
|---|---|---|
| 1 — Integration/CI | Clean candidate containing #698–#704 | Release CMake build: 618 targets passed. Full CTest: 533/533 executed passed, 2 skipped, 10 disabled. Affected Python: 29 passed; root audit unittest: 7 passed; Ruff/diff check passed. Local ASan/UBSan/Valgrind not run. Remote CI is queued. |
| 2 — Policy interventions | Local branch `codex/555-policy-interventions` | Integrated into #705. Direction-aware node/combo/category replacements and recomputed root EV/reach. |
| 3 — Combo attribution | Local branch `codex/555-combo-attribution` | Integrated into #705. Action flips and losses are persisted. A separate reach-dependent nonzero interaction counterexample is tested; this fixture's two-node interaction is zero. |
| 4 — Blocker reconstruction | Commits `d89584a3`, `8fa5309d`, included in #708 | Prior path reach is retained in reconstruction and runtime. All 80 distributions are independently recomputed; the no-prior-reach mutation reproduces 57 mismatches. Same-sum range swap rejects. |
| 5 — Four-arm blocker ablation | Commits `545a050e`, `08f48cb0`, included in #708 | Seat-symmetric opponent-only stress; native certificates for A–D × both hero seats. Seat-1 B/C/D tie; seat-0 B differs from C/D. V4 contains an eight-model finite proxy; no population inference. |
| 6 — Multi-context evidence | #706 | Target/candidate cert identity and baseline semantics fixed. No separated held-out scores. |
| 7 — Opponent robustness | #707 | Eight models, 24 native certificates; counterexample reverses target argmax vs transfer. Reversal and tie tests pass. |
| 8 — Real-card turn–river | #710, head `57f6181d` | Added a research-only export contract and tests. No solver policy probabilities are emitted. Native turn solve precomputes river strength but frozen policy certification still requires a five-card board. Exact solver-derived multi-street EV remains unsupported. |
| 9 — Strategy explanations | #709 | Certificate-to-policy checks, evidence-root verification, claim rebuild and policy-specific reach. Bundle regenerated from corrected eight-model and blocker artifacts. |
| 10 — Independent validation / integration | Local builds and tests | Independent PLO4 ranker added to #708 (4 tests). Exact all-80 blocker test reproduces 57 old errors. Full sanitizer suite and held-out candidate evaluation remain not executed. |

## Acceptance and integration status

Verified: corrected numerical reconstruction; exact node/combo interventions; exact blocker-conditioned masses with range provenance; the eighth passive opponent model and ranking reversal; 24 robustness certificates; eight A–D native blocker certificates across both hero seats; independent bounded PLO4 ranking checks; and explanation provenance/reach. Partial: held-out split is retrospective and has no held-out scores; real-card turn export contract does not emit a frozen policy. Unsupported: observed population-aware blocker prior and solver-derived multi-street turn policy. NOT EXECUTED: ASan, UBSan, Valgrind, full Debug suite and a strict held-out economic campaign. No missing value is replaced by zero.

Issue #555 remains **NOT READY FOR CLOSURE**. Numerical integrity, review remediation and bounded fixed-opponent attribution are verified. The original issue still requires honest held-out evaluation and matched candidate comparisons; those scores are absent. #459 stays deferred. Recommended merge order: #699; #700/#701; #704; #702/#703; #710; #705/#706/#707; #708; #709; #698 last. Do not merge automatically.
