# Issue #555 execution dashboard

Baseline: `origin/master` at `aecbe2a0` (December 22, 2026). Local primary checkout has unrelated user changes and was not modified.

| Workstream | Branch | Scope | Tests / evidence | Status | Blocker |
|---|---|---|---|---|---|
| Acceptance and candidate replay | `codex/555-candidate-audit` | Acceptance traceability, leakage/provenance audit, deterministic and mock LLM replay | 13 replay tests; 15 split tests; `git diff --check` | Integrated as documentation | None found in inspected replay scope; full CI delegated |
| Blocker ablation | `codex/555-blocker-audit` | Audit real solver-derived blocker feasibility | Existing blocker tests and campaign reproduction pass | Audit complete; no code change | Solver-derived conditional blocker/continuation data absent |
| Transfer and composition | `codex/555-transfer-composition` | Matched loss attribution and multi-street composition | Existing evidence audited; `git diff --check` | Integrated as documentation | No target-fit control; no independent two-street evaluator |
| Independent CI verification | `codex/555-ci-verification` | Focused tests/builds and macOS ARM64 workflow diagnosis | CTest 9/9; Python suites pass; CMake configure succeeds | Complete | Wheel and CMake Release ARM64 jobs cancelled; Ruff/pytest unavailable in local environment |
| Numerical correction and regeneration | `codex/555-numerical-fix` | Correct seat-relative combo indices and regenerate dependent artifacts | Rows/policy/transfer/complete transfer Python suites pass; root identity matches 9 profiles within 3.6e-15 chips; independent root/internal tests pass | Draft PR #699 open | GitHub CI pending |
| Historical reconstruction | `codex/555-historical-rebuild` | Reconstruct exported-row root EV from historical v1–v4 artifacts | Reproduced all four requested v3/v4 discrepancies and mismatches in all nine profiles | Integrated audit script now asserts corrected values | None for root replay |
| Independent EV oracle | `codex/555-ev-oracle` | Check per-action rows and root/internal aggregates independently | Both seats, asymmetric ranges/weights, randomized deterministic fixtures, ties/folds/showdown/continuation/reach-zero cases | Tests integrated in #699 | GitHub CI pending |
| Matched target-fit versus transfer | `codex/555-matched-fit-transfer` | Same-tree v4→v3 node-local diagnostic | 20 nodes, full coverage; target-fit regret 0–1.62994 vs transfer 0–11.85709 chips; transfer worse in 3/equal in 17 | Draft PR #700 open, stacked on #699 | No composed root EV/NashConv or fixed-opponent EV |
| Blocker and composition protocol | `codex/555-research-prep` | Preregister blocker data contract and remaining transfer/composition design | Plan only; no numerical claims | Prepared | Solver-derived blocker continuations and independent two-street evaluator absent |
| Independent pipeline review | `codex/555-pipeline-review` | Audit EV and certification pipeline | No second indexing defect; Ruff and pytest installed in isolated environment | Complete | Sanitizer validation delegated to pending GitHub CI |
| Integration | `codex/555-closure-audit` | Maintain traceability while numerical fix is open | Numerical conclusions withdrawn; PR #698 body updated | In progress | Corrected artifacts and independent validation required |

No workstream recommends closing #555 at this stage. No runtime, ABI, or production-default changes were made.

## CI detail

The focused CTest set passed all nine registered tests before numerical correction. Direct Python invocations also passed; documented skips were caused by absent optional environment configuration. CMake configuration succeeded on macOS ARM64. The local environment does not have `pytest` or `ruff` installed, so those commands were unavailable there; independent review installed an isolated venv and Ruff/pytest passed. The newest native ARM64 test job succeeded. Wheel(arm64) and CMake Release(arm64) were cancelled by workflow orchestration; a capacity rerun workflow's successful status only skipped its rerun job and does not establish those jobs passed. The earlier PR #697 ARM64 job failure is classified as workflow/concurrency cancellation with no demonstrated code regression.

## Numerical reconstruction hold

The defect was independently reproduced: v3 profile 0 exported-row root EV 1.9189098 vs certified -0.8006897; v3 profile 1 38.9453003 vs 9.3138394; v4 profile 0 38.1128467 vs 27.3991751; v4 profile 1 14.2112089 vs 34.4590259. The audit script also found mismatches in the v1/v2 profiles. Corrected artifacts now satisfy the root invariant for all nine profiles; internal-node oracle coverage is integrated. See `numerical-correction-report.md` in PR #699 for corrected fitted and transfer values.

## Expanded validation

The full local CTest run passed all 543 registered tests in 127 seconds; optional GPU and differential cases were skipped/disabled where hardware or configuration was unavailable. The four #555 CTest targets pass 4/4. The four affected Python files pass both unittest and isolated pytest (`52 passed`, `42 subtests passed`); Ruff passes on changed Python files. GitHub CI, including ASan/UBSan, remains pending.
