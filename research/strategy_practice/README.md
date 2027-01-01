# EV-aware offline concept practice

This package is an additive research workflow over verified
pe-strategy-knowledge/v1 artifacts. It does not change the existing
gto_trainer CLI or pe_strategy_practice C API, require a UI/LLM/network, or
collect participant data. The domain selects exercises and scores responses;
the JSON/filesystem adapter and CLI own I/O.

## Plan an offline practice session

Create a pe-strategy-practice-request/v1 JSON file using
request.schema.json. Give it one or more local knowledge bundle paths,
family assignments keyed as BUNDLE_SHA256#EVIDENCE_ID, and at least one
held-out assessment family disjoint from practice families. The plan fails
closed on stale bundles, unknown evidence, unsupported actions, or any family
overlap.

Each assignment may include `related_family_ids` for canonical board-isomorphism,
tree, range, or trajectory groups shared by otherwise distinct evidence rows.
Every related family must stay within one split. Use the same canonical board
isomorphism identifier for suit-equivalent items; the planner validates supplied
identifiers and will not infer suit equivalence from opaque card masks.

Categories with explicit quotas:

- frequency_memory: recall mixed-action probabilities. EV is not required.
- high_reach_material_ev_loss: rank positive-reach rows by
  reach-weighted local EV regret.
- near_indifference: select complete-EV rows whose top two action values
  differ by at most the configured threshold.
- high_cost_rare_error: select a rare-reach row only when its weighted local
  regret exceeds the configured cost threshold.
- blocker_draw_contrast and context_counterexample: require two verified
  row references plus a hashed hand_features artifact. Changed feature
  values must differ and declared controls must match. Context comparisons
  require distinct decision-context hashes. They are labeled descriptive;
  pairs do not establish causal rules.

Selection is seeded and deterministic. Canonical hash tie-breaks make the
same request and seed reproduce the same exercise IDs and order. The plan
records quota availability/shortfalls, source hashes, evidence IDs, context,
legal actions, difficulty, and deterministic evidence-based explanation.
Rows are not reused across exercises. Missing EVs are never imputed.

## Generate equal-budget schedule plans

The `compare` command accepts a `pe-strategy-practice-comparison-request/v1`
with a shared seed, item budget, declared time budget, and per-policy category
quotas. It creates `adaptive`, `fixed_curriculum`, `uniform_random`, and
`ev_only` plans with the same held-out family assignments. Fixed plans use a
stable evidence order; uniform plans randomize within the declared category
quotas from the seed; adaptive plans use the evidence-based ranking above;
EV-only plans accept only economic-loss categories. Every arm must fill the
exact item budget or comparison generation fails. The output manifest links
the individual restartable plan files and records the shared budgets.

The time budget is declared in the manifest and must be applied consistently
by the study operator. The command does not claim that a learner spent that
time and emits no assessment outcomes. Score each arm with the existing blind
assessment workflow and its delayed timing gate before comparing held-out
metrics.

## Simulate schedule mechanics

The additive `simulate` command and `simulate_schedules` domain function
compare `adaptive`, `fixed_curriculum`, `uniform_random` and `ev_only`
policies under one equal `session_budget` of item attempts and time units.
The simulation uses the verified practice rows and enforces bounded
`max_difficulty`, `exploration_quota` and `review_interval` settings from the
optional top-level `schedule` request object.

Each policy reports its ordered schedule, selection reason, exposure number,
delayed review status, category exposure, source bundle and context hashes,
denominators and coverage for economic, frequency-only, rare-costly and
near-indifference concepts. Missing-EV rows are excluded from economic
denominators and recorded separately; solver reach remains `reach_weight`,
while observed opportunities and manually selected favorites are not inferred.
Repeated calls with the same inputs and seed reproduce the same
`simulation_sha256`. The simulation reports explicit coverage denominators and
makes no human learning, transfer or win-rate claim. Score a frozen held-out
blind assessment separately with the delayed assessment workflow.

## Score three outcomes separately

- Frequency memory: multiclass Brier loss, sum((estimate - target)^2).
- Mixed-policy fidelity: total variation between played action counts and
  the target strategy mix, 0.5 * sum(abs(observed - target)).
- Economic decision: conditional EV regret, max(action EV) - chosen EV,
  in the source units. It is unavailable when any required EV is missing.

The assessment session reports coverage and scored/unavailable counts. It does
not interpret exercise scores as human learning effects.

## Record a delayed blind assessment

Assessment requests may include `practice_completed_at_utc`,
`assessment_at_utc`, `minimum_delay_seconds`, and `learner_view_path` together.
The assessor verifies that the view exactly matches the private held-out plan,
requires timezone-aware timestamps, and rejects an assessment before the
declared minimum delay. The session records the elapsed interval and marks the
timestamps as caller-declared; this is scheduling metadata, not proof of actual
study or a claim about retention effectiveness. Sessions without these fields
keep the existing immediate assessment behavior.

## CLI

From the repository root:

    python3 -m research.strategy_practice.cli plan --input REQUEST.json --output PLAN.json
    python3 -m research.strategy_practice.cli plan --input ASSESSMENT-REQUEST.json --output PRIVATE-KEY.json --learner-output LEARNER-VIEW.json
    python3 -m research.strategy_practice.cli compare --input COMPARISON-REQUEST.json --output COMPARISON.json
    python3 -m research.strategy_practice.cli simulate --input REQUEST.json --output SIMULATION.json
    python3 -m research.strategy_practice.cli assess --input ASSESSMENT.json --output SESSION.json
    python3 -m research.strategy_practice.cli protocol --output STUDY-PROTOCOL.json

For `exercise_split: "assessment"`, `plan` requires `--learner-output` and
writes two artifacts: the private plan (the scoring key; keep it with the
offline assessor) and a separate `pe-strategy-practice-blind-assessment/v1`
learner view. The learner view omits target frequencies, EVs, explanations,
feature annotations and family assignments. Share only this view before the
response is recorded. The assessor's `plan_path` must point to the private
plan, never to the learner view. The blind view contract is in
`blind-assessment.schema.json`.

An assessment request uses pe-strategy-practice-assessment/v1 and
assessment.schema.json, local
bundle_paths, a plan_path, and a responses map keyed by exercise ID.
Answers may include frequency_estimate, played_action_counts, and
selected_action_id. Explicit abstentions are retained and counted separately;
items without responses are reported as not answered. Pairwise comparisons
accept left/right/no_difference/uncertain and are not given fabricated numeric
scores.

The generated protocol is design_only_not_run: proposed arms are raw solver
frequency practice, deterministic concepts, and optional evidence-grounded LLM
explanations. It calls for equal study time, baseline assessment,
counterbalanced/randomized assignment, predeclared outcomes, uncertainty and
power planning. Human work requires opt-in, consent and appropriate review.
No effectiveness or win-rate claim is emitted without an actual study.

Synthetic tests cover equal-EV 70/30 scoring, a material EV error, rare/high
reach quotas, missing EVs, blocker/draw and context contrasts, stale artifacts,
family leakage, reproducibility, offline session output, and protocol
guardrails. These validate mechanics, not pedagogy.
