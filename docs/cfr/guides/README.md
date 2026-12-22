# CFR Solver Documentation Suite

This folder groups all references related to the multiway postflop CFR
adapter.  Each guide focuses on a different stage of the workflow so you
can jump directly to the topic you need.

| Guide | Purpose | Status |
|-------|---------|--------|
| CFR Tree Format | Reference for predefined-tree JSON (profiles, nodes, validation) | planned — use `mpf_tree.h` and `mpf_run_with_metrics --help` |
| CFR Metrics | Runtime metrics API, snapshots, examples | planned — CLI/API exist, standalone guide absent |
| Linear CFR reference lane | LCFR regret and strategy weighting, preset and supported CPU F64 lane (issue #350) | ✅ — see `linear_cfr.md` |
| CFR algorithm reference lanes | PCFR+, HS-PCFR+ (15/30), PDCFR+, and WOP-CFR with explicit CPU F64 capability gates (issues #339–#341) | ✅ — see `predictive_cfr_plus.md` |
| VAD-CFR reproduction | VAD-CFR update ordering, persistent EWMA, warm-start and validity metadata from arXiv 2602.16928v3 (issue #341) | ✅ — see `vad_cfr.md` |
| Multiplayer Convergence Metrics | NashConv, per-player BR gaps, units, guarantees, sampling metadata (issue #234), and externally funded splash semantics, supported lanes and limits (issue #586) | ✅ — see `convergence_metrics.md` |
| Memory Metrics | bytes per infoset, subsystem breakdown, precision trade-offs, explicit storage tiers, adapter separation (issue #235) | ✅ — see `memory_metrics.md` |
| Adaptive Precision Policy | per-block adaptive RAM tiers with explicit error budgets, action-order guard and configured storage capability (issue #355) | experimental CPU prototype; checkpoint/restart remains refused — see `adaptive_precision.md` |
| Preflop solver checkpoints | `pe-preflop-solve` `--checkpoint`/`--resume`: the game fingerprint, what a resume refuses, and how to restart a solve whose checkpoint predates the root fingerprint (issue #586) | ✅ — see `preflop_solver_checkpoints.md` |
| PLO5/PLO6 Range Syntax | rank patterns, the suit-shape grammar, what is refused, resource guard (issue #236) | ✅ — see `plo_range_syntax.md` |
| Conditional Card Removal | the posterior-range invariant for sampled deals, the exact oracle, what the suite rejects (issue #259) | ✅ — see `conditional_card_removal.md` |
| Confidence-Guided Best Response | sampled BR decisions that stop once the best action is resolved: union-bound sequential intervals, re-estimated values, telemetry, benchmarks (issue #257), the default sampled measurement since issue #274 | ✅ — see `confidence_guided_best_response.md` |
| Local Portfolio CFR | full-information Hedge mixture of caller-owned policies under one shared action-utility vector, with a meta-regret bound (issue #357) | experimental scalar domain primitive; CFR integration and expert guarantee remain open — see `portfolio_cfr.md` |
| Adaptive Variance Sampling | variance-driven chance replication for Lane B: budget rule, unbiasedness (R fixed beforehand, 1/R weights), groups, trajectory cap, telemetry, benchmarks (issue #256) | ✅ — see `adaptive_variance_sampling.md` |
| Multilevel Residual MCCFR | importance-weighted coupled residual levels, predictable adaptive level probabilities, common target-measure and coupling contract (issue #360) | ✅ — see `mr_mccfr.md` |
| Uncertainty-Aware Work Prioritisation | ordering work by how undecided a decision is: the gap/spread score, geometric buckets, the coverage tier, aging, telemetry, why it is a layer rather than a change to `pe_work_schedule()` (issue #258), the call site that spends the bucket on the sampled BR's per-decision sample cap (issue #271), and the solve-level benchmarks on the four workloads (issue #258) | ✅ — see `work_priority_scheduling.md` |
| Safe Subgame Boundary CFV Comparison | conservative interval comparison of resolved vs blueprint opponent CFVs, with an explicit inconclusive result; diagnostic only (issue #352) | ✅ — see `safe_subgame_boundary.md` |
| Certificate-Driven CFR Allocation | frozen-snapshot evidence validation, stale-certificate work, cost-normalized heuristic scheduling, and independent best-certificate tracking (issue #356) | experimental scheduling primitive; not wired into traversal and makes no convergence claim — see `cd_cfr_scheduler.md` |
| Sparse Disjoint-Set Algebra | sparse opponent subset moments and inclusion-exclusion for exact three-player compatible mass (issue #358) | experimental mass-only operator; showdown payoff integration and crossover evidence remain open — see `dsas.md` |
| PLO Hand Features | PLO4/5/6 made hands, draws, blockers and private structure under two-plus-three; bucket keys; strategy aggregation (issue #238) | ✅ — see `plo_hand_features.md` |
| Strategy Analysis Context | solver-domain context compatibility, canonical action descriptors, bounded reach/EV row streaming, strict Monker coverage, optional component-artifact hash verification, trainer EV evidence sidecars, capped pe-preflop-action-ev/v1 diagnostic path, versioned downstream scoring eligibility with fixture examples, bounded conditional action masses and blocker ablation for frozen river contexts, and exact reach over an explicit host-supplied game (issues #455–#456) | automatic game/range reconstruction from native or Monker sources and concrete-combo mapping remain open — see `strategy_analysis_context.md` |
| Retained Strategic Value | bounded baseline-relative row aggregation over common support, explicit policy/reach/EV provenance, local regret, conservative denominator uncertainty, bounded PLO4 BR comparison, and opt-in native JSON reporting (issue #553) | experimental; full independent fixture matrix and fitted-rule export remain open — see `retained_value_metrics.md` |
| Integer Strategy Scorecards | exhaustive signed-point/threshold search under support, coverage, complexity and state budgets; consumer-neutral JSON artifact (issue #554) | experimental; held-out evaluation and independent PLO4 best-response certification remain open — see `strategy_scorecards.md` |
| River blocker-ablation benchmark | bounded PLO4 river comparison of a frozen reduced-game equilibrium reference, blocker-blind and nuts-only heuristics, and a full conditional feature policy under matched tuning/feature budgets, exact EVs, fixed-model versus adaptation evaluation, and held-out contexts/models (issue #555) | research adapter; full-tree equilibrium and population claims remain unsupported — see `river_blocker_ablation.md` |
| Cross-context held-out transfer | explicit hash-bound action mapping from a source rule candidate to a distinct held-out context, with family holdout checks, rejection of incompatible mappings, in-domain versus held-out metrics and recomputed claims, on both the synthetic fixture and real PLO4 solver-profile v1/v2/v3 rows, including cross-fixture v3 targets (issue #555) | research adapter; finite declared rows only, mapping semantics unproven and no independent BR — see `cross_context_transfer.md` |
| Complete transferred policy certification | builds complete frozen PLO4 river target policies from source made-category rules through explicit node-type action mappings, certifies each supported policy with `pe-plo4-certify` on the exact target tree and ranges, rejects uncovered target categories without fallback, adds a bounded v4 source fixture covering categories 5 and 7, and reports paired NashConv, exploitability and BR gaps versus the target solver profile (issue #555) | research adapter; finite declared profiles only, three v3 transfers supported and certified but worse, one v2-source experiment unsupported, no population claim — see `solver_complete_policy_transfer.md` |
| Solver-resolved PLO4 profiles | two DCFR-solved weighted PLO4 river profiles on a multi-size pot-limit raise tree family with independent canonical profile hash validation, exact source and per-combo argmax certification, paired NashConv deltas and limits (issue #555) | research adapter; finite declared profiles only, no population claim or rule export — see `solver_plo4_profiles.md` |
| Solver-profile rule/scorecard export | exports every decision node of nine solver-resolved PLO4 river profiles across three declared tree families and nine boards in four fixtures as versioned `pe-strategy-context/v1` CSV sidecars and `pe-strategy-rule-rows/v1` rows with exact conditional action EVs verified against certified policy values, and runs `pe-strategy-rules` scorecard learning on two-action nodes and mixed rule extraction on nodes with three or more actions (issue #555) | research adapter; descriptive same-row fits, no population claim — see `solver_profile_rows.md` |
| Solver-policy exact certification | builds complete frozen PLO4 river policies from the fitted scorecards and mixed rules across three fixture families and seven boards, certifies each with `pe-plo4-certify` on the same tree and ranges, and reports paired NashConv, exploitability and BR gaps versus the source profiles (issue #555) | research adapter; finite declared profiles only, six fitted profiles worse and one better, no population or transfer claim — see `solver_policy_certification.md` |
| Recorded LLM candidate replay | offline replay of versioned recorded candidate proposals through the typed rule grammar, explicit rejection reasons, preserved abstention, recomputed claims, deterministic baselines under shared budget and GO/NO-GO (issue #555) | research adapter; recorded mock runs only, no live model client or real-model result — see `llm_candidate_replay.md` |
| Population model calibration | smoothed aggregate action frequencies, marginal confidence intervals, finite-set maximin action values, reach-adjusted root impact, an exact rational robust-exploitation advisor, a versioned synthetic observation contract and deterministic group/chronological corpus splits (issues #460, #558) | experimental primitives, offline split assignment and finite-model research fixtures; solver-lane integration remains open — see `population_model_calibration.md` |
| Reach-Weighted Strategic Constraints | exact per-hand aggregate event probabilities weighted by decision reach, fixed locks, sequence-form rational LP oracle, constrained versus unconstrained BR diagnostics, solver v3 callback port, lock export, #455 analysis rows, a bounded six-seat Hold'em fixture and a real-card/range heads-up river example (issue #531) | research adapter; one_hand Hold'em fixtures only, no multi-actor or PLO4 claim, periodic relock unsupported for aggregate constraints — see `strategic_constraints.md` |
| Preflop strategy transfer metrics | Explicit RFI action mapping, limper-context frequency and local EV deltas (issue #459) | domain contract and synthetic fixture; matched NLHE/PLO4 scenario campaign remains open — see `preflop_strategy_transfer.md` |
| Omaha Hi/Lo 8-or-Better | PLO4/5/6 Hi/Lo showdowns: selecting it, two-plus-three for both halves, side-pot splitting, rake order, what is refused (issue #237) | ✅ — see `omaha_hilo8.md` |
| PLO4 River Certificate | heads-up PLO4 river exploitability: declared tree and ranges, exact vs not_certified labels, the `pe-plo4-certification/v1` schema and a certified example (issue #283) | ✅ — see `plo4_river_certification.md` |
| Delta Sweep | experimental fixed-board sparse reach updates, CFR+/DCFR/HS-PCFR+(30) reach probe, error budget and measured limitations (issue #354) | prototype — see `delta_sweep.md` |
| CFR Export Results | Post-run result exports (JSON / CSV) | planned — see `mpf_dump_results` |
| CFR Performance | Perf counters & instrumentation tips | planned |
| CFR Data Pipeline | End-to-end walkthrough: build tree → run → monitor → export | planned — see `examples/4way_postflop/` |
| Hand Abstraction via Clustering | k-means hand clustering (FEAT-04): features, `.pe_bkt`, solver wiring | ✅ |
| Counterexample-Guided Abstraction Refinement | original-game witness conflict, impact/cost ranking, and deterministic two-medoid bucket split (issue #359) | experimental domain proposal; no abstraction-error certificate — see `cgar.md` |
| Subgame Re-solving | CFR-D gadget re-solving from a blueprint (FEAT-05): value constraints, API, 2-player | ✅ |

| Composed Multiple-Street Protocols | Versioned protocol composition over existing typed rule bundles, deterministic resolution, exact two-street oracle, matched ablations, reach diagnostics, held-out Pareto report and explicit unsupported PLO4 status (issue #610) | research adapter; PLO4 two-street root evaluation unsupported — see `multi_street_protocols.md` |
| Versioned Abstraction Policies | Stable policy IDs, declared capabilities, identity, lossless suit and strength presets, model provenance, versioned artifacts and explicit unsupported lanes (issue #349) | ✅ — see `abstraction_policies.md` |
| Solver SIMD kernels | selectable scalar/NEON/AVX2/AVX-512 dense kernels, OS-aware runtime resolution, differential tests, independent certification and same-host benchmark (issue #628) | ✅ — see `solver_simd_kernels.md` |
| PLO4 blocker-aware mass index | cached subset-key compatible-mass aggregation, legacy switch, dense/sparse measurements, memory, break-even and frozen BR gate (issue #633) | ✅ — see `plo4_blocker_mass.md` |
| Metal CFR+/DCFR updates | fused F32 Metal update kernel, explicit refusal of unsupported modes, persistent buffers, phase/memory metrics and same-host go/no-go (issue #631) | experimental opt-in; no-go for default on Apple M5 — see `metal_cfr_updates.md` |
| PLO4 cross-backend matrix | versioned per-cell algorithm/ISA/precision matrix, explicit unsupported cells, independent frozen-policy certification, #355 parity, #285 memory gate and gated ranking (issue #627) | ✅ — see `plo4_cross_backend_matrix.md` |
| PLO4 closing flop call EV | exact joint folded-range enumeration, 666/820 board controls, independent rational oracle, versioned fixture and digest, separate from certification/exploitability (issue #659) | ✅ — see `plo4_flop_call_ev.md` |

## CLI helpers

Feature 5 introduces two utilities (built in `tools/`):

- `mpf_run_with_metrics` – loads a tree, runs CFR, streams metrics, and
  optionally saves a checkpoint and node-key map.
- `mpf_dump_results` – reloads the tree + checkpoint + node map and
  exports JSON/CSV summaries using the export API.

See the CFR data pipeline documentation and `examples/4way_postflop/` for concrete
usage.

Additional example: `examples/heads_up_river/` runs a deeper two-player
river tree, produces JSON + CSV exports, and showcases EV aggregation.

## GPU CFR pipeline

The GPU production track now converts the classic hash-map CFR storage to
dense matrix buffers before handing them to the CUDA/OpenCL backends. Use
`cfr_convert_to_matrix()` to transform an existing `cfr_storage_t` into a
row-major matrix (`regrets`, `avg_strategy`, per-infoset metadata). The
companion `cfr_convert_from_matrix()` helper restores CPU storage, making
round-trips straightforward when debugging or checkpointing hybrid runs.

The PLO turn GPU capability audit and end-to-end decision rule are in
[`gpu_plo_turn_decision_gate.md`](gpu_plo_turn_decision_gate.md). It documents
the current evaluator/CFR device coverage and the CPU baseline a future walk
kernel must beat; it adds no GPU kernel.

## Remaining work

- Migration notes and FAQ covering new solver options.
- Additional tutorials/QA once more tooling lands.
