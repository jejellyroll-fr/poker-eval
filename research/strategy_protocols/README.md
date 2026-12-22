# Composed multi-street strategy protocols

This offline research adapter implements the protocol-composition contract from
issue #610. It does not add a betting tree, solver, rules grammar, hot-path
runtime, LLM, or network dependency. Rule bundles use the existing
`pe-strategy-rules/v1` typed predicate/action grammar and are referenced by
canonical SHA-256 in a sealed `pe-strategy-protocol/v1` artifact.

## Protocol artifact

A protocol declares `initial_stage`, `feature_schema_revision`, and a set of
stages. Each stage carries:

- a complete decision context (decision-context, tree, frozen-policy, ordered
  history, range and chance provenance hashes; variant, deck, street, actor,
  two-player seat count, board, canonical legal actions and public history);
- an explicit `allowed_features` allowlist (`public.*` or the acting player's
  `private.*` only);
- a `rule_bundle_id` pointing to an embedded complete `pe-strategy-rules/v1`
  bundle whose content digest, context hash, tree hash, frozen-policy hash and
  action count must match the stage exactly;
- an `action_map` from rule action keys to canonical legal action descriptors;
- ordered `rules` with dense precedence, one finite threshold predicate and one
  mapped action;
- a fallback of `source_policy`, explicit `action`, or explicit `abstain`;
- `transitions` for every legal action to the next declared stage or a terminal
  `null`.

Validation rejects hidden opponent information, future-card features, stale or
modified rule bundles, mismatched game trees, duplicate or cyclic stages,
unreachable stages, history/action mismatches, board changes within a street,
board removal across streets, multiway seats and unsupported variants such as
PLO5/PLO6. `verify_protocol` checks the sealed `protocol_sha256`.

## Exact two-street oracle

`domain.py` contains an independent abstract three-rank heads-up two-street
game with ante 1, bet sizes 1 and 2, fold/call responses and showdown. It is
not NLHE or PLO4. All six ordered distinct-rank deals are enumerated; the
oracle computes exact root EV, exact joint reach, normalized range updates,
zero-reach decisions and a frozen-continuation local loss for each hero
information set. The evaluation compares:

- the frozen source policy root EV;
- the composed protocol root EV with the opponent fixed to the source policy;
- the naive sum of frozen local losses versus the exact root loss, with an
  explicit `counterexample_detected` flag when they differ;
- matched ablations: `reference` (source fallback everywhere),
  `first_street_only` (simplify the first abstract betting round only),
  `second_street_only` (simplify the second abstract betting round only), and
  `all_supported_streets` (both abstract betting rounds);
- reach diagnostics including maximum and source-reach-weighted total
  variation drift and zero-reach changes.

Fallback `source_policy` gives complete policies. Explicit `abstain` produces
`complete: false`, `root_ev: null`, and a separately reported coverage fraction
over positive-reach hero information sets.

## PLO4 status

The bounded real-card PLO4 two-street context in the report is explicitly
`unsupported`: this module has no independently evaluated PLO4 two-street
root-policy traversal, best-response adapter or exact reach join. The report
contains no numeric PLO4 EV claim and keeps `plo4_bounded.status: unsupported`.

## Complexity/EV Pareto report and held-out split

`build_pareto_report` evaluates deterministic candidate protocols with 0, 1,
2, 4 and all available hero-stage rules. It reports rules, predicates,
exceptions, fallback stages, action-map entries and total rule units against
root EV loss on the full deal set, a four-deal train subset and a disjoint
two-deal held-out subset. The report carries a canonical manifest and
`report_sha256`, verified by `verify_pareto_report`. Finite-fixture results are
not population, cognitive or learning evidence.

## Commands

```sh
python -m research.strategy_protocols.cli verify --protocol protocol.json
python -m research.strategy_protocols.cli resolve --protocol protocol.json \
  --stage seat0_s0_root --features-json '{"private.rank_bucket":2,...}'
python -m research.strategy_protocols.cli evaluate --protocol protocol.json \
  --source-policy source-policy.json --output evaluation.json
python -m research.strategy_protocols.cli pareto --output pareto.json
```

`build_oracle_protocol` provides the test fixture generator for protocol
artifacts matching the exact oracle stages. `protocol.schema.json` and
`evaluation.schema.json` publish the artifact shapes.
