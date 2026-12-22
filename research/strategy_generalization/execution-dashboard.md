# Issue #555 execution dashboard

Campaign baseline refreshed 2026-12-22. Primary checkout had pre-existing dirty/conflicted files and remains untouched. Latest existing PR heads: #698 `f9561a7e`, #699 `7267c30c`, #700 `38e91f31`, #701 `7ddd0b0e`, #702 `ba9b78e8`, #703 `9bae1649`, #704 `fde4d6b4`. All visible review threads were resolved at campaign start; latest refresh confirms zero unresolved threads across these PRs. No PR is merged and #555 remains open.

## Existing PRs

| Workstream | Branch / head | Evidence and validation | Status / dependency |
|---|---|---|---|
| Numerical foundation | [#699](https://github.com/jejellyroll-fr/poker-eval/pull/699), `codex/555-numerical-fix` / `7267c30c` | Strict rejection of non-finite rows, malformed reach/probabilities/EVs, and invalid references/tolerances. Nine profile roots reconstruct within `3.55e-15` chips. | Corrected; no open review threads. Base for #700–#703. CI mostly queued. |
| Canonical mapping and matched transfer | [#700](https://github.com/jejellyroll-fr/poker-eval/pull/700), `codex/555-matched-fit-transfer` / `38e91f31` | Shared resolver used before candidate scoring. Identity and certified mapping cover 20/20 nodes; regenerated canonical report matches 20/20, with zero mismatches/rejections. Target-fit is in-sample; additional deterministic baselines remain absent. | Corrected; no open review threads. #704 is stacked on latest head. |
| Generic fixed-opponent evaluator | [#701](https://github.com/jejellyroll-fr/poker-eval/pull/701), `codex/555-fixed-opponent-ev` / `7ddd0b0e` | Scale-aware comparisons, validated DAG traversal, malformed-input tests and a small exhaustive oracle. Six focused tests passed. | Review resolved; base is #699. Full CI queued. |
| Blocker readiness and reconstruction | [#702](https://github.com/jejellyroll-fr/poker-eval/pull/702), `codex/555-solver-blocker` / `ba9b78e8` | Capability status is `PARTIAL`. Available aggregate EV rows do not encode blocker-conditioned opponent masses. No numeric effect is substituted or fabricated. Five focused tests passed. | Readiness fix complete. New conditional-range reconstruction is active in the current campaign; depends on target profile/tree/range evidence from #704. |
| Abstract protocol composition | [#703](https://github.com/jejellyroll-fr/poker-eval/pull/703), `codex/555-turn-river` / `9bae1649` | Exact abstract two-stage oracle with policy-dependent reach, digest compatibility and exact numeric checks. Seven focused tests passed. | Review resolved. Real-card PLO4 turn tree and frozen turn policy are not present, so the real-card experiment remains unsupported. |
| PLO4 fixed-opponent and complete profiles | [#704](https://github.com/jejellyroll-fr/poker-eval/pull/704), `codex/555-policy-artifacts` / `fde4d6b4`, based on #700 | Five full profiles and ten separate seat-replacement vectors. Native and exhaustive compatible-hand traversal agree within `1.5e-14` chips. Canonical transfer hash `c91600ea…`; artifact publication is immutable and post-certification. Target-fit argmax is explicitly in-sample. 23 focused tests passed. | Review resolved. One bounded board/range/tree and one source-target pair; broader models and contexts remain open. |
| Scientific docs and acceptance | [#698](https://github.com/jejellyroll-fr/poker-eval/pull/698), `codex/555-closure-audit` / `f9561a7e` | Reports now include five full-profile certificates, ten seat-replacement EVs, matched versus cross-family attribution, canonical-transfer evidence and the remaining blocker/multi-street limits. | Documentation refreshed after numerical evidence; keep last in merge order. |

## New campaign agents

| Agent | Ownership | Branch / dependency | Status and current evidence |
|---|---|---|---|
| 1 — Integration and CI | Clean integration candidate, branch ancestry, CI queue diagnosis | Isolated integration worktree; all seven existing PRs | In progress. No merge or push authorized. |
| 2 — Policy interventions | Reusable offline node/combo/category intervention engine | `codex/555-policy-interventions`, commit `c954f379`; based on #704 | Implemented and locally tested (3 passed); exact one-node/two-node EVs reproduced. Awaiting independent review. |
| 3 — Combo attribution / interactions | Independent combo oracle, subset attribution, nonzero interaction counterexample | `codex/555-combo-attribution`; separate implementation | In progress, independent of Agent 2. |
| 4 — Blocker-conditioned opponent distributions | Conditional mass adapter, action distributions and reach reconstruction | Isolated follow-up based on #702 with #704 artifacts as explicit data input | In progress. Locally reproduced fold targets: nodes 30/45 are `0.2439657584`/`0.3431400112` for three combos; `AcAhKcKh` is `0.8400803718`/`0.9370886665` with one compatible opponent combo. |
| 5 — Four-arm blocker ablation | Reference, blocker-blind, nuts-only and full conditional variants | Depends on Agent 4 outputs; separate branch/worktree | Pending dependency capacity. |
| 6 — Multi-context campaign | Manifest and matched benchmark expansion across supported profiles | Separate branch/worktree; reuse existing nine profiles first | Pending dependency capacity. |
| 7 — Opponent-model robustness | Nominal/worst-case finite opponent-set evaluation | Reuse #558 contracts; separate branch/worktree | Pending dependency capacity. |
| 8 — Real-card turn–river | Frozen-policy PLO4 composition using existing solver operators | Focused follow-up to #703; requires turn betting tree and frozen policies | Prior feasibility check found no such persisted inputs. Agent will seek a bounded implementation after Wave 1 capacity opens; no numerical result accepted yet. |
| 9 — Explanation artifact | Deterministic offline evidence artifact and consumer docs | Reuse #556 and verified interventions/blocker outputs | Pending validated source artifacts. |
| 10 — Adversarial scientific review | Independent terminal/root checks, mutation/metamorphic cases | Read-only first; distinct from implementation agents | Pending capacity; prior oracle shares repository Omaha ranking and this common-mode risk remains recorded. |

## Acceptance and integration

The original mandatory #555 criteria remain distinct from optional research extensions. Numerical and bounded matched fixed-opponent foundations are verified; held-out baseline families, solver-derived blocker effects and real-card multi-street composition remain incomplete. New interaction, robustness and explanation work must not be used to weaken original acceptance criteria or claim unsupported generality.

Current local focused validation is green for the reported scoped suites. GitHub CI is still heavily queued; no complete seven-PR CMake/CTest/sanitizer integration result is available yet. Do not treat queued or skipped checks as passed.

Issue #555 remains **NOT READY FOR CLOSURE**. Issue #459 remains deferred. Do not merge automatically. Preferred integration order: #699; #700 and #701; #704; #702 and #703; #698. New intervention, attribution and blocker branches require independent review before proposing focused follow-up PRs.
