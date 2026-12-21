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

## Real solver-profile rows (v1/v2/v3, including cross-fixture targets)

`research/strategy_generalization/solver_profile_transfer.py` connects this
evaluator to the real exported rows of the v1, v2 and v3 solver-resolved PLO4
profiles instead of the synthetic fixture rows. The versioned plan
`research/strategy_generalization/fixtures/solver-profile-transfer-v1.json`
declares target pairs in v1 (three), v2 (five) and v3 (four cross-fixture
pairs from v1/v2 sources), twelve pairs in total, each with an explicit
hash-bound action mapping.

For each pair the adapter runs `solver_profile_rows.py` live, takes the
selected source and target decision-node rows, converts them to the transfer
row contract (`made_hand_score` from `made_category`, reach weights, source
probabilities and conditional action EVs), and derives a deterministic typed
candidate from source-row made-category weighted EVs. Candidate claims are the
recomputed source-context metrics, so the held-out evaluator flags them when
the target context differs.

| Pair | Fixture family | Source | Target | Mapping |
|------|----------------|--------|--------|---------|
| `v1-profile0-node24-to-profile1-node27` | `plo4-river-multi-size-raise-v1` | `plo4-solver-multi-size-0`, node `24`, seat `0`, `r/bet:0.5/raise:1/all-in` | `plo4-solver-multi-size-1`, node `27`, seat `0`, `r/bet:1` | `0 -> 0`, `1 -> 2` (`fold -> fold`, `call-all-in -> all-in`) |
| `v1-profile0-node9-to-profile1-node12-seat1` | `plo4-river-multi-size-raise-v1` | `plo4-solver-multi-size-0`, node `9`, seat `1`, `r/check/bet:0.5/raise:1/all-in` | `plo4-solver-multi-size-1`, node `12`, seat `1`, `r/check/bet:1` | `0 -> 0`, `1 -> 2` (`fold -> fold`, `call-all-in -> all-in`) |
| `v1-profile0-node18-to-profile1-node18-raise1-identity` | `plo4-river-multi-size-raise-v1` | `plo4-solver-multi-size-0`, node `18`, seat `0`, `r/bet:0.5` | `plo4-solver-multi-size-1`, node `18`, seat `0`, `r/bet:0.5` | identity `0 -> 0`, `1 -> 1`, `2 -> 2` (`fold`, `call`, `raise:1`) |
| `v2-profile0-node12-to-profile1-node30` | `plo4-river-mixed-sizes-v1` | `plo4-solver-mixed-sizes-0`, node `12`, seat `0`, `r/check/bet:0.25/raise:0.5/raise:0.5/all-in` | `plo4-solver-mixed-sizes-1`, node `30`, seat `0`, `r/bet:0.25/raise:0.5/raise:0.5` | `0 -> 0`, `1 -> 2` (`fold -> fold`, `call-all-in -> all-in`) |
| `v2-profile0-node24-to-profile1-node36-raise05-identity` | `plo4-river-mixed-sizes-v1` | `plo4-solver-mixed-sizes-0`, node `24`, seat `0`, `r/bet:0.25` | `plo4-solver-mixed-sizes-1`, node `36`, seat `0`, `r/bet:0.75` | identity `0 -> 0`, `1 -> 1`, `2 -> 2` (`fold`, `call`, `raise:0.5`) |
| `v2-profile0-node18-to-profile1-node30-all-in-identity` | `plo4-river-mixed-sizes-v1` | `plo4-solver-mixed-sizes-0`, node `18`, seat `0`, `r/check/bet:0.75/raise:0.5` | `plo4-solver-mixed-sizes-1`, node `30`, seat `0`, `r/bet:0.25/raise:0.5/raise:0.5` | identity `0 -> 0`, `1 -> 1`, `2 -> 2` (`fold`, `call`, `all-in`) |
| `v2-profile0-node33-to-profile2-node39-seat1` | `plo4-river-mixed-sizes-v1` | `plo4-solver-mixed-sizes-0`, node `33`, seat `1`, `r/bet:0.25/raise:0.5/raise:0.5/all-in` | `plo4-solver-mixed-sizes-2`, node `39`, seat `1`, `r/bet:0.75/raise:0.5` | `0 -> 0`, `1 -> 2` (`fold -> fold`, `call-all-in -> all-in`) |
| `v2-profile0-node27-to-profile2-node15-seat1-identity` | `plo4-river-mixed-sizes-v1` | `plo4-solver-mixed-sizes-0`, node `27`, seat `1`, `r/bet:0.25/raise:0.5` | `plo4-solver-mixed-sizes-2`, node `15`, seat `1`, `r/check/bet:0.75` | identity `0 -> 0`, `1 -> 1`, `2 -> 2` (`fold`, `call`, `raise:0.5`) |
| `v1-profile0-node24-to-v3-profile0-node42-seat0` | `plo4-river-multi-size-raise-v1 -> plo4-river-two-raise-sizes-v1` | `plo4-solver-multi-size-0`, node `24`, seat `0`, `r/bet:0.5/raise:1/all-in` | `plo4-solver-two-raise-0`, node `42`, seat `0`, `r/bet:0.5/raise:1/all-in` | identity `0 -> 0`, `1 -> 1` (`fold`, `call-all-in`) |
| `v1-profile0-node12-to-v3-profile0-node18-seat1` | `plo4-river-multi-size-raise-v1 -> plo4-river-two-raise-sizes-v1` | `plo4-solver-multi-size-0`, node `12`, seat `1`, `r/check/bet:1` | `plo4-solver-two-raise-0`, node `18`, seat `1`, `r/check/bet:1` | `0 -> 0`, `1 -> 1`, `2 -> 3` (`fold -> fold`, `call -> call`, `all-in -> all-in`, skipping target `raise:0.5`) |
| `v2-profile1-node30-to-v3-profile1-node12-seat0` | `plo4-river-mixed-sizes-v1 -> plo4-river-two-raise-sizes-v1` | `plo4-solver-mixed-sizes-1`, node `30`, seat `0`, `r/bet:0.25/raise:0.5/raise:0.5` | `plo4-solver-two-raise-1`, node `12`, seat `0`, `r/check/bet:0.5/raise:1` | identity `0 -> 0`, `1 -> 1`, `2 -> 2` (`fold`, `call`, `all-in`) |
| `v2-profile1-node39-to-v3-profile1-node39-seat1` | `plo4-river-mixed-sizes-v1 -> plo4-river-two-raise-sizes-v1` | `plo4-solver-mixed-sizes-1`, node `39`, seat `1`, `r/bet:0.75/raise:0.5` | `plo4-solver-two-raise-1`, node `39`, seat `1`, `r/bet:0.5/raise:1` | identity `0 -> 0`, `1 -> 1`, `2 -> 2` (`fold`, `call`, `all-in`) |

All twelve pairs change the board and range families; the four cross-fixture
pairs also change the tree family and target the independent v3 profiles. Every
pair uses distinct source and target profiles. Across the plan the pairs cover
both acting seats (`0` and `1`) in each target fixture, bet sizes `0.25`,
`0.5`, `0.75` and `1.0`, and raise sizes `0.5` and `1.0`. The source action
sets are `[fold, call-all-in]` with the `0 -> 0`, `1 -> 1` or `1 -> 2` mapping,
or three-action `[fold, call, raise:1]`, `[fold, call, raise:0.5]` and
`[fold, call, all-in]` with the identity mapping or the `2 -> 3` mapping to the
four-action v3 target. The third v2 profile `plo4-solver-mixed-sizes-2`
(board `Jh8d4s3cKd`) has made categories `1` and `3` at seat 1, matching the
seat-1 categories of `plo4-solver-mixed-sizes-0`, so two v2 seat-1 pairs
target it with covered rows; without that profile the two original v2 profiles
have disjoint seat-1 made-category support (`{1, 3}` versus `{2, 4, 6}`). The third v2 profile `plo4-solver-mixed-sizes-2`
(board `Jh8d4s3cKd`) has made categories `1` and `3` at seat 1, matching the
seat-1 categories of `plo4-solver-mixed-sizes-0`, so two v2 seat-1 pairs
target it with covered rows; without that profile the two original v2 profiles
have disjoint seat-1 made-category support (`{1, 3}` versus `{2, 4, 6}`).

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
It covers 12 pairs (targets in v1: 3, v2: 5, v3: 4; 4 cross-fixture pairs),
48 source rows, 48 target rows, both acting seats in each target fixture, and
both declared raise sizes. In-domain evaluation covers all 4 rows in all 12
pairs; local regret is `0.0` in eight pairs and `0.0573322410797208` (v2 raise
identity), `0.0422604707576564` (v2 all-in identity),
`0.5299794438033688` (v2 seat-1 all-in pair) and `13.904183921628801`
(v2 seat-1 identity pair) in the other four.
Held-out coverage ranges from `0.15838859617985618` to `1.0`, local regret from
`0.0` to `176.7465101976036`, signed EV delta from `-176.53929985557238` to
`186.5958810428851`, and total variation from `0.11136034036063339` to
`0.9567920969926117`. Per pair:

| Pair | In-domain delta | Held-out coverage | Held-out regret | Held-out delta | Held-out TV |
|------|-----------------|-------------------|-----------------|----------------|-------------|
| `v1-profile0-node24-to-profile1-node27` | `1.51489750745493` | `1.0` | `7.674840637022828` | `-4.135452641762393` | `0.2971583504595478` |
| `v1-profile0-node9-to-profile1-node12-seat1` | `7.141560628962112` | `1.0` | `1.4445939270150117` | `82.7185661598124` | `0.8950617051946578` |
| `v1-profile0-node18-to-profile1-node18-raise1-identity` | `2.3469262907136503` | `1.0` | `5.591003713413171` | `-4.140880822042289` | `0.3628017097498804` |
| `v2-profile0-node12-to-profile1-node30` | `0.27464756336445856` | `0.791006145343142` | `19.94028982527705` | `-18.824236848586857` | `0.9549659967759386` |
| `v2-profile0-node24-to-profile1-node36-raise05-identity` | `1.916999719237222` | `0.37634062971029414` | `61.69325458378607` | `-58.66139388481905` | `0.9523155885304543` |
| `v2-profile0-node18-to-profile1-node30-all-in-identity` | `4.638262275285839` | `0.791006145343142` | `19.94028982527705` | `-18.824236848586857` | `0.9549659967759386` |
| `v2-profile0-node33-to-profile2-node39-seat1` | `28.726025327301112` | `1.0` | `124.34421581969269` | `-61.67654180701045` | `0.614838058182164` |
| `v2-profile0-node27-to-profile2-node15-seat1-identity` | `25.20356772392908` | `1.0` | `48.04246483622595` | `-22.712470146581527` | `0.9567920969926117` |
| `v1-profile0-node24-to-v3-profile0-node42-seat0` | `1.51489750745493` | `1.0` | `176.7465101976036` | `-176.53929985557238` | `0.5868581956364876` |
| `v1-profile0-node12-to-v3-profile0-node18-seat1` | `10.082275570221803` | `1.0` | `29.980365998226` | `-14.006206290325801` | `0.11136034036063339` |
| `v2-profile1-node30-to-v3-profile1-node12-seat0` | `3.3659462814729966` | `0.526028623777641` | `0.0` | `12.71307757288703` | `0.15578514076729072` |
| `v2-profile1-node39-to-v3-profile1-node39-seat1` | `22.958257631221404` | `0.15838859617985618` | `0.0` | `186.5958810428851` | `0.908430964445681` |

All twelve held-out evaluations flag source-context claims as false where
target metrics differ. Held-out local regret exceeds in-domain regret in ten of
twelve pairs; in the two v3 profile-1 pairs both regrets are `0.0` on covered
rows. NashConv, exploitability and certificates remain `unsupported` in these
local row reports, and independent best response remains unsupported here; a
separate adapter builds and certifies complete transferred policies for
supported v3 target profiles in
`solver_complete_policy_transfer.md`.

## Limits

The legacy fixture is synthetic. The solver-profile adapter uses real exported
rows from the declared v1/v2/v3 profiles, with target pairs in v1 (3), v2 (5)
and v3 (4, cross-fixture from v1/v2 sources) and four rows per node. Acting
seats differ across pairs, and both seats are covered in each target fixture;
each pair still requires the same acting seat on both sides under the transfer
contract. The adapter does not certify population validity, global
exploitability, full-tree equilibrium quality or transfer to other games. The
hash binds the explicit mapping but does not prove semantic equivalence,
including identity mappings, the `2 -> 3` mapping to the four-action v3 target,
and the zero held-out regret on covered v3 profile-1 rows with partial coverage. Incompatible contexts remain unsupported. Real LLM
candidate-generation evidence remains outstanding for #555.
