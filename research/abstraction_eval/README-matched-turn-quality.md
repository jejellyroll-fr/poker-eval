# Matched original-game quality on turn and river

The [recorded experiment](matched_turn_quality_results.json) compares identity,
card-only, action-only and combined abstractions on the bounded PLO4/5/6
fixtures. Each run uses the same weighted private hands, ordered public cards,
betting rules and payoff for its width. The original-game evaluator permits
the removed opening bet in a best response. It never observes the opposing
hand or future cards.

Run from the repository root with a new output path.
Campaign execution requires the POSIX `resource` module for peak RSS.
Report auditing remains available on platforms without it.

```sh
python3 -m research.abstraction_eval.matched_turn_quality \
  --output /tmp/matched-turn-quality.json --checkpoints 10 100 500 --repeats 3
python3 -m research.abstraction_eval.audit_matched_turn /tmp/matched-turn-quality.json
python3 -m research.abstraction_eval.audit_matched_turn \
  research/abstraction_eval/matched_turn_quality_results.json \
  --frozen research/abstraction_eval/frozen_turn_policies_v1.json.gz
python3 -m unittest research.abstraction_eval.test_matched_turn_quality
python3 -m unittest research.abstraction_eval.test_audit_matched_turn
```

The audit checks fixture hashes, counts compatible private deals and ordered
runouts from the declared cards, and checks run and checkpoint coverage, the sum of
original-game deviation gains, cumulative timings and target crossings. It
recomputes the matched comparisons from the repetitions. Consistency does not
authenticate the report or independently certify the best-response evaluator.
The declared fixture must also match the canonical specification for its
PLO width. The audit independently counts information sets from legal
observations and public betting histories, including zero-reach rows.
With `--frozen`, it also audits the archived policies and reconciles every timed
checkpoint's value, per-player gains, NashConv, internal NashConv and policy
row count against the archive. The timed runs did not record policy hashes,
so agreement of measurements does not establish identical policy bytes.

New runs use `pe-matched-turn-quality/v2` and record a SHA-256 digest of
the canonical, sorted policy rows at each timed checkpoint. Hashing is included
in verification time. With `--frozen`, the audit checks these digests against
the actual archived policy rows as well as comparing the measurements. The
historical v1 report remains readable and has no timed policy identity.

The target is the sum of unilateral gains in BB. A crossing is the first
observed checkpoint and includes the preceding checkpoint as a lower bracket.
An unreached target is censored. Speed ratios require both the candidate and
identity to reach the same target in every repetition. Solve time excludes
verification. End-to-end time includes cold preprocessing, solve and cumulative
checkpoint verification, and excludes process startup. Peak RSS is measured
in a fresh process for each repetition. Wall timings vary by machine.

At 500 iterations, identity reaches approximately 0.236, 0.240 and 0.121 BB
original NashConv for PLO4/5/6. Card-only reaches 0.194, 0.195 and 0.251 BB.
Action-only and combined remain above 8 BB. These small fixtures do not
establish full-deck quality or production speed.

## Independent frozen-policy audit

The [frozen policy archive](frozen_turn_policies_v1.json.gz) contains all
36 checkpoints for the three hand widths and four abstraction modes. The
independent evaluator enumerates the public betting tree and groups compatible
deals by revealed cards and the responding player's private hand. It verifies
the policy value and each unrestricted unilateral gain. It also recomputes
the internal NashConv using the declared card and action restrictions.
New audit outputs include the two restricted deviation gains separately. An independent
bit-mask ranker and rational chance enumeration also cross-check every
showdown and deal weight against the training fixture.
The audit checks complete policy coverage, hashes and checkpoint coverage.
It does not certify full-deck play. The separate exhaustive five-card control
checks all 2,598,960 hands, 7,462 distinct ranks and the standard category
counts against the training ranker.

```sh
python3 -m research.abstraction_eval.frozen_turn_audit \
  --output research/abstraction_eval/frozen_turn_policies_v1.json.gz --audit
python3 -m research.abstraction_eval.frozen_turn_audit --output /tmp/new-frozen.json.gz
python3 -m unittest research.abstraction_eval.test_frozen_turn_audit
python3 -m research.abstraction_eval.independent_plo_rank
```
