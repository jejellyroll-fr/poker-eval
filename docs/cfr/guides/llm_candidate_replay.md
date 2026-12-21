# Recorded LLM candidate replay (#555)

`research/strategy_generalization/llm_candidate_replay.py` is an offline
research adapter for issue #555. It replays versioned recorded candidate
proposals through the typed integer-rule grammar, recomputes every numeric
metric from the held-out rows, and keeps rejected and abstaining runs in the
report. It has no model client, makes no live calls and adds no runtime
dependency.

## Fixture contract

The versioned fixture is
`research/strategy_generalization/fixtures/llm-proposals-replay-v1.json`. It
declares one frozen decision context, an allowlisted feature set
(`made_hand_score`, `blocker_strength`), a shared budget (`max_rules` `2`,
`max_features` `1`), separate training and held-out rows, and
a list of recorded runs. Each run records `run_id`, `model_id`,
`prompt_version`, settings (`temperature`, `max_tokens`, `seed`), license,
`tokens_in`, `tokens_out`, `wall_time_ms`, `cost_usd`, the raw candidate
object and its canonical `candidate_sha256`.

Validation rejects duplicate run IDs, unknown fields, negative or non-finite
metadata, non-distinct training and held-out exports, and invalid hash
digests. For every run the adapter:

1. recomputes the canonical SHA-256 of the candidate and rejects a mismatch as
   `provenance_mismatch`;
2. validates the candidate against the typed grammar, allowlist, exact context
   and legal actions, mapping failures to explicit reasons:
   `fabricated_feature`, `illegal_action`, `missing_or_mismatched_context`,
   `contradictory_predicates` or `malformed_candidate`;
3. rejects programs above the shared rule or feature budget as
   `unbounded_program`;
4. marks a valid candidate that matches no positive-reach held-out row as
   `abstained`;
5. evaluates remaining candidates through `evaluate_candidate`, hashes and
   recomputes submitted claims, and flags false or unsupported claims.

Deterministic baselines on the same held-out rows are `uniform_legal_action`,
`lowest_action_id` and a constant action selected by training conditional EV.
All arms share the same rows, features and budget. The report publishes a
GO/NO-GO decision: GO only if at least one evaluated recorded proposal covers
at least the best baseline coverage, has local regret strictly below every
deterministic baseline and has no false or unsupported claims.

## Reproduction

```sh
python3 research/strategy_generalization/llm_candidate_replay.py \
  research/strategy_generalization/fixtures/llm-proposals-replay-v1.json \
  --output research/strategy_generalization/results/llm-proposals-replay-v1.json
python3 tests/test_strategy_llm_candidate_replay.py
```

The recorded report is
`research/strategy_generalization/results/llm-proposals-replay-v1.json`. Ten
recorded mock runs use one model ID and one prompt version with distinct seeds:
2 evaluated, 1 abstained and 7 rejected, with each rejection reason occurring
once. The accurate proposal has coverage `0.8` and local regret `2.5`; the
partial proposal has coverage `0.6` and recomputed local regret `10/3`, while
its claimed `3.0` is flagged as a false claim and its `certificate` claim as
unsupported. Deterministic baselines have local regret `2.2` (uniform), `3.2`
(lowest action ID) and `1.2` (training-selected constant action `1`). No
evaluated proposal beats `1.2`, so the decision is **NO-GO**.

## Limits

The runs are recorded offline mock proposals, not outputs of a live model.
The fixture is finite and synthetic: it does not estimate uncertainty,
population validity, transfer or full-tree equilibrium quality. Candidate
claims and certificates are never trusted. Real-model candidate-generation
evidence remains outstanding for #555.
