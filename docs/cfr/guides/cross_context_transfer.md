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

## Real solver-profile rows (v1/v2)

`research/strategy_generalization/solver_profile_transfer.py` connects this
evaluator to the real exported rows of the v1 and v2 solver-resolved PLO4
profiles instead of the synthetic fixture rows. The versioned plan
`research/strategy_generalization/fixtures/solver-profile-transfer-v1.json`
declares two pairs and an explicit hash-bound action mapping.

For each pair the adapter runs `solver_profile_rows.py` live, takes the
selected source and target decision-node rows, converts them to the transfer
row contract (`made_hand_score` from `made_category`, reach weights, source
probabilities and conditional action EVs), and derives a deterministic typed
candidate from source-row made-category weighted EVs. Candidate claims are the
recomputed source-context metrics, so the held-out evaluator flags them when
the target context differs.

| Pair | Fixture family | Source node | Target node | Mapping |
|------|----------------|-------------|-------------|---------|
| `v1-profile0-node24-to-profile1-node27` | `plo4-river-multi-size-raise-v1` | `plo4-solver-multi-size-0`, node `24`, player `0` | `plo4-solver-multi-size-1`, node `27`, player `0` | `0 -> 0`, `1 -> 2` (`fold -> fold`, `call-all-in -> all-in`) |
| `v2-profile0-node12-to-profile1-node30` | `plo4-river-mixed-sizes-v1` | `plo4-solver-mixed-sizes-0`, node `12`, player `0` | `plo4-solver-mixed-sizes-1`, node `30`, player `0` | `0 -> 0`, `1 -> 2` (`fold -> fold`, `call-all-in -> all-in`) |

The source nodes have legal actions `[fold, call-all-in]` (integer IDs `0, 1`)
and the target nodes have `[fold, call, all-in]` (`0, 1, 2`). Both pairs change
the board and range families; the target rows come from distinct profiles in
v1 or v2.

```sh
python3 research/strategy_generalization/solver_profile_transfer.py \
  research/strategy_generalization/fixtures/solver-profile-transfer-v1.json \
  --lane-a build/macos/tools/pe-plo4-lane-a \
  --certify build/macos/tools/pe-plo4-certify \
  --strategy-rules build/macos/tools/pe-strategy-rules \
  --output research/strategy_generalization/results/solver-profile-transfer-plo4-v1.json
python3 tests/test_strategy_solver_profile_transfer.py
```

The recorded result is
`research/strategy_generalization/results/solver-profile-transfer-plo4-v1.json`.
For v1 the in-domain evaluation covers all 4 rows with zero local regret,
signed EV delta `1.51489750745493` and total variation `0.05204768327961281`;
the held-out evaluation also covers all 4 rows but local regret rises to
`7.674840637022828`, signed EV delta is `-4.135452641762393` (transfer loss
`4.135452641762393`) and total variation is `0.2971583504595478`. For v2 the
in-domain evaluation covers all 4 rows with zero local regret, signed EV delta
`0.27464756336445856` and total variation `0.003493297194156743`; the held-out
evaluation covers `1/4` rows (coverage `0.791006145343142`), local regret is
`19.94028982527705`, signed EV delta is `-18.824236848586857` (transfer loss
`18.824236848586857`) and total variation is `0.9549659967759386`. Both held-out
evaluations flag the source-context claims as false where the target metrics
differ; NashConv and certificates remain `unsupported`.

## Limits

The legacy fixture is synthetic. The solver-profile adapter uses real exported
rows from the declared v1/v2 profiles, but covers only one pair per fixture and
four rows per node. The adapter does not certify population validity, global
exploitability, full-tree equilibrium quality or transfer to other games. The
hash binds the explicit mapping but does not prove semantic equivalence.
Incompatible contexts remain unsupported. Real LLM candidate-generation
evidence remains outstanding for #555.
