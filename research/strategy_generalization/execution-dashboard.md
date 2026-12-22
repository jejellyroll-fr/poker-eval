# Issue #555 execution dashboard

Baseline: `origin/master` at `aecbe2a0` (December 22, 2026). Local primary checkout has unrelated user changes and was not modified.

| Workstream | Branch | Scope | Tests / evidence | Status | Blocker |
|---|---|---|---|---|---|
| Acceptance and candidate replay | `codex/555-candidate-audit` | Acceptance traceability, leakage/provenance audit, deterministic and mock LLM replay | 13 replay tests; 15 split tests; `git diff --check` | Integrated as documentation | None found in inspected replay scope; full CI delegated |
| Blocker ablation | `codex/555-blocker-audit` | Audit real solver-derived blocker feasibility | Existing blocker tests and campaign reproduction pass | Audit complete; no code change | Solver-derived conditional blocker/continuation data absent |
| Transfer and composition | `codex/555-transfer-composition` | Matched loss attribution and multi-street composition | Existing evidence audited; `git diff --check` | Integrated as documentation | No target-fit control; no independent two-street evaluator |
| Independent CI verification | `codex/555-ci-verification` | Focused tests/builds and macOS ARM64 workflow diagnosis | CTest 9/9; Python suites pass; CMake configure succeeds | Complete | Wheel and CMake Release ARM64 jobs cancelled; Ruff/pytest unavailable in local environment |
| Numerical correction | `codex/555-numerical-fix` | Correct seat-relative combo indices and regression | 17 test module cases pass (7 optional-config skips); mutation fails on old code | Draft PR #699 open | Dependent artifacts not regenerated |
| Historical reconstruction | `codex/555-historical-rebuild` | Reconstruct exported-row root EV from committed v1–v4 artifacts | Reproduces all four requested v3/v4 discrepancies and finds discrepancies in all nine profiles | Script prepared; conclusions suspended | Await corrected exports |
| Independent EV oracle | `codex/555-ev-oracle` | Check per-action rows and root aggregate independently | Baseline test fails on seat 1 with asymmetric 2-vs-3 ranges; seat 0 passes | Test prepared | Rerun after correction; internal node extensions pending |
| Research continuation | `codex/555-research-prep` | Preregister target-fit/transfer and blocker data contract | Plan only; no numerical claims | Prepared | Requires corrected EV invariants and solver blocker continuation data |
| Independent pipeline review | `codex/555-pipeline-review` | Audit EV and certification pipeline | Targeted tests and Ruff pass; no second indexing defect found | Complete | Full CTest/sanitizer not run in review worktree |
| Integration | `codex/555-closure-audit` | Maintain traceability while numerical fix is open | Numerical conclusions withdrawn; PR #698 body updated | In progress | Corrected artifacts and independent validation required |

No workstream recommends closing #555 at this stage. No runtime, ABI, or production-default changes were made.

## CI detail

The focused CTest set passed all nine registered tests before numerical correction. Direct Python invocations also passed; documented skips were caused by absent optional environment configuration. CMake configuration succeeded on macOS ARM64. The local environment does not have `pytest` or `ruff` installed, so those commands were unavailable there; independent review installed an isolated venv and Ruff/pytest passed. The newest native ARM64 test job succeeded. Wheel(arm64) and CMake Release(arm64) were cancelled by workflow orchestration; a capacity rerun workflow's successful status only skipped its rerun job and does not establish those jobs passed. The earlier PR #697 ARM64 job failure is classified as workflow/concurrency cancellation with no demonstrated code regression.

## Numerical reconstruction hold

The defect was independently reproduced: v3 profile 0 exported-row root EV 1.9189098 vs certified -0.8006897; v3 profile 1 38.9453003 vs 9.3138394; v4 profile 0 38.1128467 vs 27.3991751; v4 profile 1 14.2112089 vs 34.4590259. The audit script also finds mismatches for the v1/v2 profiles, so all nine profiles require verification. These are historical pre-fix discrepancies only. Do not treat any dependent fit, transfer, NashConv, or economic interpretation as valid until regenerated and checked against independent root/internal EV identities.
