# Cross-context held-out transfer (#555)

`research/strategy_generalization/cross_context_transfer.py` is an offline
research adapter for issue #555. It reuses typed candidate rules and local
metrics, then measures a source policy on a distinct held-out context only
when a declared action mapping connects the two legal action sets. It adds no
solver dependency, runtime change or live assistance.

## Explicit mapping contract

The transfer manifest declares source and target context descriptors, legal
actions, board/range/tree family labels, a total source-to-target action map
and a canonical `sha256:` mapping hash. The validator requires:

- distinct source and target context hashes;
- the same game variant, street, acting seat and seat count;
- at least one changed board, range or tree family;
- one mapping for every source legal action, with values in the target legal
  actions;
- an exact canonical hash match for the declared mapping.

Many-to-one action translations are allowed when the mapping is explicit and
hash-bound. A mapping without these properties, an incompatible game context,
or a new context with no mapping is rejected. The hash binds the declaration;
it does not prove semantic equivalence of the mapped action.

## Metrics and claims

The report evaluates the candidate in its source context and on the held-out
target context. Held-out rows must use the declared target context and target
legal actions. The transferred policy applies candidate rules to target-row
features, then maps the selected source action to the target action.

For each context the report gives reach-weighted coverage and abstentions,
local best-action regret, signed EV delta against the frozen row baseline,
total variation and, on the held-out context, a separate transfer loss versus
the target baseline. Degradation between contexts is descriptive and not a
causal or population estimate.

Candidate numeric claims are hashed and recomputed. False or unsupported
claims are reported, never trusted. NashConv, exploitability, certificates and
independent best response remain unsupported. Missing features, malformed
rows, wrong contexts and all-abstaining result sets fail closed.

## Fixture and reproduction

The versioned fixture is
`research/strategy_generalization/fixtures/cross-context-transfer-v1.json`. It
contains synthetic source and held-out rows with changed board, range and tree
family labels. The source action mapping is `0 -> 2` and `1 -> 0` into a target
action set `[0, 1, 2]`.

```sh
python3 research/strategy_generalization/cross_context_transfer.py \
  research/strategy_generalization/fixtures/cross-context-transfer-v1.json \
  --output build/cross-context-transfer.json
python3 tests/test_strategy_cross_context_transfer.py
```

For this fixture, the in-domain evaluation has coverage `0.75`, zero local
regret, signed EV delta `2.5` and total variation `0.416667`. The held-out
evaluation has coverage `0.833333`, local regret `1.6`, signed EV delta `-0.44`
(transfer loss `0.44` versus the target baseline) and total variation `0.56`.
Candidate claims for coverage and regret match in-domain values but are flagged
`false_claims` on the held-out context; `nash_conv` is an unsupported claim in
both contexts.

## Limits

The fixture is synthetic and not produced from diverse solver-resolved
profiles. The adapter does not certify population validity, global
exploitability, full-tree equilibrium quality or transfer to other games.
Incompatible contexts remain unsupported. Real LLM candidate-generation
evidence remains outstanding for #555.
