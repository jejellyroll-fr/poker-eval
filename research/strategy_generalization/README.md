# Strategy generalization research protocol

This package starts the reproducible split-manifest layer for issue #555. It
is an offline research adapter and does not add a solver dependency or change
runtime behavior.

## Grouped split manifest

`splits.py` reads `pe-strategy-generalization-campaign/v1` JSON. Every case
records hashes for its exact game context and exported rows, plus stable IDs
for its solver tree family, board/suit-isomorphism class, range family, and
trajectory. Cases sharing any one of these protected identifiers are joined
into one connected group. This prevents duplicate row exports or contexts,
suit-isomorphic boards, sibling trees/ranges, or checkpoints from the same
trajectory crossing a split. An exact context hash cannot be assigned to two
different board isomorphism classes.

The campaign seed deterministically assigns whole groups to training,
validation, and a final test partition. The report includes all source hashes,
group IDs, split membership, and explicit false claims for any strategy
evaluation or model-supplied numerical result. The script does not read or
modify source exports.

```sh
python research/strategy_generalization/splits.py \
  campaign.json --output split-report.json
```

Each case has this shape:

```json
{
  "case_id": "plo4-river-board-family-01",
  "game_context_sha256": "<64 lowercase hex characters>",
  "rows_sha256": "<64 lowercase hex characters>",
  "tree_family": "river-tree-v1",
  "board_isomorphism_class": "board-class-01",
  "range_family": "weighted-range-01",
  "trajectory_id": "solver-seed-01"
}
```

The campaign requires at least three independent connected groups. This
minimum ensures train, validation, and test are each non-empty. A shared
identifier joins cases transitively, so a group that becomes too large fails
instead of silently leaking across partitions.

## Typed replay candidates

`candidate_replay.py` accepts only bounded integer score rules over a caller
provided feature allowlist. It rejects fabricated features, illegal actions,
duplicate predicates, contradictory overlapping rules, malformed claims, and
context transfers without an exact SHA-256 match. There is no model client;
the same interface can replay a checked-in/mock proposal in CI.

For supported fixture rows, the verifier selects actions and recomputes
coverage, local regret, EV delta versus the source, and total variation from
reach weights, action EVs, and source probabilities. It hashes candidate
claims for audit, flags false and unsupported claims, and never consumes their
values as evidence. Its report states that it contains no certificate and
that independent best response is unsupported.
These finite-fixture metrics do not substitute for the bounded PLO4 profile
certifier.

`evaluate_deterministic_baselines` measures uniform legal action and
lowest-action-ID policies on the same held-out rows. A validated integer
scorecard proposal can be passed through `evaluate_candidate`, which recomputes
the same metrics over its covered rows. The caller must pass rows from the
final held-out partition; this module does not promote training or validation
rows into test evidence.

## Issue #554 comparison fixture

`compare_scorecard_fixture.py` runs the existing C `pe-strategy-rules` CLI
twice on the versioned four-row PLO4 flop fixture: once for the integer
scorecard and once for the dominance-rule sweep. It also selects a constant
action using training EV only and evaluates it on the identical held-out rows.
It rejects the comparison unless scorecard and dominance rule share the same
context, held-out rows, coverage, and declared complexity units. Both are
evaluated with a maximum complexity budget of two units. The constant-action
baseline is evaluated under that same budget; its realized complexity is zero,
so it is reported as a cheaper point rather than mislabeled as an equal-size
model.

The recorded result is in
[`results/scorecard-comparison-synthetic-v1.json`](results/scorecard-comparison-synthetic-v1.json).
On this tiny synthetic fixture, the scorecard and dominance rule each have
complexity 2 and 100% coverage; held-out mean local EV loss is 2.5 for the
scorecard and 7.5 for the rule. The scorecard therefore improves by 5 EV units
per reach over the matched rule. It ties the training-selected constant action
baseline at 2.5, so it shows no gain over that simpler policy. The training
source favors action 0 by frequency (3:1), while conditional EV favors action
1 (7.5 versus 2.5). No variance estimate is justified by four rows.

## Bounded exact PLO4 profile matrix

CTest runs the scorecard fixture three times with deterministic profile IDs.
The profiles vary rank-pattern board, disjoint two-combo ranges and weights,
pot, stacks, and bet size; each has fresh decision-context hashes. Each source
and simplified policy is evaluated by the exact same-game PLO4 river
best-response certifier. The study adapter rejects duplicate profile, board,
range, or context identities and publishes per-profile NashConv plus
descriptive min/max/mean deltas:

```sh
for profile in 0 1 2; do
  PE_STRATEGY_GENERALIZATION_PROFILE="$profile" \
  PE_STRATEGY_GENERALIZATION_BR_REPORT="/tmp/plo4-br-$profile.json" \
    build/macos/tests/test_pe_strategy_scorecard
done
python research/strategy_generalization/run_bounded_study.py \
  --tool build/macos/tools/pe-strategy-rules \
  --br-report /tmp/plo4-br-0.json /tmp/plo4-br-1.json /tmp/plo4-br-2.json \
  --output research/strategy_generalization/results/bounded-study-synthetic-v2.json
```

In this fixed synthetic matrix, the simplified policy has a larger NashConv
than its source in all three profiles: the paired increase ranges from 7.5 to
18.25 chips (mean 13.25). This is an exact result for these declared fixtures,
not a confidence interval, population estimate, or proof about other PLO
games. The matrix shares one fold/call tree family; it does not establish
cross-context transfer. The separate four-row flop comparison still ties the
lower-complexity training-selected constant baseline. The report retains
NO-GO for production use of LLM-proposed rules because no real-model result is
available and the current fixtures provide no benefit over the simpler
baseline.

## River blocker-ablation benchmark (#555)

`river_blocker_ablation.py` implements the river blocker-ablation heuristic
family requested by #555. It reuses the #558 exact PLO4 river fixture and
operators, #455 action-EV/reach provenance, #553 retained-value semantics and
#554 matched-budget scorecard principles in an offline rational adapter.

The versioned fixture
[`fixtures/river-blocker-ablation-v1.json`](fixtures/river-blocker-ablation-v1.json)
has a development context (`2c7d9hKs3d`) and a rank-shifted held-out context
(`5cTdQh3s6d`) with distinct board/range family labels. All contexts share the
same legal actions (`check`, `bet:10chips`, `bet:20chips`), pot, stack, rake and
hero reach. Development models are nominal and compatible; both contexts also
include `held_out` and `misspecified` model families.

The report compares:

- `frozen_equilibrium_reference`: exact mixed equilibrium of the declared
  reduced one-decision normal-form game with opponent pure fold/call/raise
  columns and compatible-range average showdown. It is not a full-tree PLO4
  equilibrium certificate.
- `blocker_blind_population_heuristic`: aggregate response frequencies and
  blocker-blind full-range check/call averages. It retains showdown strength
  and excludes all hero blocker removal, fold-conditioned blockers, unblocker
  effects and per-combo response policies.
- `nuts_blocker_only_heuristic`: removes only hero-blocked top-ranked opponent
  combos from the range average. It excludes non-nuts blockers, fold-conditioned
  blockers, unblocker fold-removal effects and per-combo response policies.
- `full_conditional_feature_policy`: exact compatible range, per-combo model
  responses, compatible action masses and exact check/bet EVs, including fold
  removal/unblocker effects but never the hidden opponent combo.

All candidate arms share the same safety-margin tuning grid (`0`, `1/10`,
`1/2`), tuning state budget and feature budget. Tuning uses only development
contexts and nominal models; the selected margin is frozen before held-out and
non-nominal model evaluation. Fixed-model evaluation (choices frozen from the
context nominal model) and bounded model adaptation are reported separately.

Metrics per context/model/mode/arm include weighted candidate, reference,
baseline and full-conditional EV, local regret, signed EV delta, signed
relative policy loss, baseline-relative recovery with explicit numerator and
denominator status, decision flips with tie tolerance,
near-indifference/far-from-threshold strata, coverage/abstention,
non-inferiority margin and absolute per-row loss-ceiling status. Zero
compatible range mass becomes an abstention with unavailable EV.

```sh
python3 research/strategy_generalization/river_blocker_ablation.py \
  research/strategy_generalization/fixtures/river-blocker-ablation-v1.json \
  --output build/river-blocker-ablation.json
python3 tests/test_strategy_river_blocker_ablation.py
```

In the synthetic fixture, tuning selects safety margin `1/2` for the
blocker-blind and nuts-only arms and `0` for the full conditional arm. On the
development nominal model, adaptation gives weighted EV `5.35` for the blind
and nuts arms (local regret `0.916667`, two flips, non-inferiority `fail`) and
`6.266667` for the full conditional policy (zero regret, non-inferiority
`pass`); the frozen reference gives `3.8`. On development
`compatible-raised`, fixed full-conditional EV is `6.266667` while adaptation
gives `7.766667`. Several recovery groups are explicitly `inconclusive`
because the reference does not beat the uniform baseline; no simplification
success is assumed. Compatible models with equal aggregate fold/call/raise
frequencies leave blocker-blind and nuts-only choices unchanged while the full
conditional arm changes, and equal action policies produce exactly zero
relative loss even when combo EVs differ.

The adapter does not certify full-tree equilibrium quality (reported
`unsupported`; reuse the bounded PLO4 BR study above), population validity,
transfer to other games, or a C scorecard artifact. The Python heuristics only
reuse the declared tuning/feature budget semantics.

## Cross-context held-out transfer (#555)

`cross_context_transfer.py` lets a typed rule candidate from one source context
be evaluated on a distinct held-out target context only through a declared
action mapping. The mapping is total over the source legal actions, maps only
to legal target actions, allows validated many-to-one translations, and is
bound by a canonical SHA-256 hash. Source and target must keep the same game
variant, street, acting seat and seat count, must have distinct context
hashes, and must change at least one declared board, range or tree family.
Missing mappings, illegal target actions, hash mismatches, incompatible game
contexts, wrong target-row contexts and missing features are rejected. A new
context without this explicit mapping remains unsupported.

The versioned fixture
[`fixtures/cross-context-transfer-v1.json`](fixtures/cross-context-transfer-v1.json)
has synthetic source and held-out target rows with different board, range and
tree family labels. The source policy maps source actions `0 -> 2` and `1 -> 0`
into a target action set `[0, 1, 2]`.

The report contains an in-domain evaluation and a held-out-context evaluation.
Both report reach-weighted coverage, local best-action regret, signed EV delta
against the frozen row baseline, total variation, abstention, a separate
transfer loss versus the target baseline, and descriptive degradation between
the two contexts. The held-out report hashes candidate claims, never
trusts them, recomputes numeric claims on the target rows, and marks NashConv,
exploitability and certificates `unsupported`.

```sh
python3 research/strategy_generalization/cross_context_transfer.py \
  research/strategy_generalization/fixtures/cross-context-transfer-v1.json \
  --output build/cross-context-transfer.json
python3 tests/test_strategy_cross_context_transfer.py
```

In the synthetic fixture, the in-domain evaluation has coverage `0.75`, zero
local regret, signed EV delta `2.5` and total variation `0.416667`. The
held-out evaluation has coverage `0.833333`, local regret `1.6`, signed EV
delta `-0.44` (transfer loss `0.44` versus the target baseline) and total
variation `0.56`. Candidate claims for coverage and regret match in-domain
values but are flagged `false_claims` on the held-out context; `nash_conv` is
reported as an unsupported claim in both. This is a finite synthetic adapter;
the hash binds the declared mapping but cannot prove its semantic equivalence,
and it does not establish population validity or full-tree equilibrium quality.

`solver_profile_transfer.py` connects `cross_context_transfer.py` to real
exported rows from the solver-profile v1/v2/v3 fixtures. Its versioned plan
[`fixtures/solver-profile-transfer-v1.json`](fixtures/solver-profile-transfer-v1.json)
declares target pairs in v1 (three), v2 (five) and v3 (four cross-fixture pairs
from v1/v2 sources), twelve pairs in total, with explicit hash-bound mappings.
The original eight pairs cover seats `0` and `1` in each fixture. The four new
cross-fixture pairs target the independent v3 profiles: two v1-to-v3 pairs cover
seats `0` and `1` of `plo4-solver-two-raise-0`, including a `2 -> 3` mapping
from source `all-in` to target `all-in` while skipping target `raise:0.5`; two
v2-to-v3 pairs cover seats `0` and `1` of `plo4-solver-two-raise-1` with the
identity mapping on `fold`, `call` and `all-in`. The v3 pair mappings include
`0 -> 0`, `1 -> 1`, `2 -> 2`, and `0 -> 0`, `1 -> 1`, `2 -> 3`. Across the plan,
both acting seats and bet sizes `0.25`, `0.5`, `0.75` and `1.0` and raise sizes
`0.5` and `1.0` are covered. The v2 fixture has a third profile,
`plo4-solver-mixed-sizes-2` on board `Jh8d4s3cKd`, whose seat-1 made categories
`1` and `3` overlap those of `plo4-solver-mixed-sizes-0`, enabling two v2
seat-1 pairs toward that profile. For each pair the adapter runs
`solver_profile_rows.py` live, converts the selected decision-node rows to the
transfer contract, derives a deterministic typed candidate from made-category
weighted EVs, and evaluates it in-domain and on the target rows. The recorded
report is
[`results/solver-profile-transfer-plo4-v1.json`](results/solver-profile-transfer-plo4-v1.json).
It has 48 source rows and 48 target rows across the twelve pairs. Held-out
coverage ranges from `0.15838859617985618` to `1.0`, local regret from `0.0` to
`176.7465101976036`, and signed EV delta from `-176.53929985557238` to
`12.71307757288703`. All twelve held-out evaluations flag source-context claims
as false where target metrics differ, and held-out local regret exceeds
in-domain regret in ten of twelve pairs; in the two v3 profile-1 pairs both
regrets are `0.0` on covered rows. The source and target nodes are finite real
solver-profile rows; mapping semantic equivalence remains a declared assumption.

## Complete transferred policy certification (#555)

`solver_complete_policy_transfer.py` builds complete target policies from
source-profile made-category argmax rules and explicit hash-bound node-type
action mappings, then certifies them independently with `pe-plo4-certify`.
The versioned plan
[`fixtures/solver-complete-policy-transfer-v1.json`](fixtures/solver-complete-policy-transfer-v1.json)
declares four experiments targeting the independent v3 profiles. The v1
profile-0 to v3 profile-0 experiment covers all target categories and produces
a complete certified policy: target source NashConv `1.790377442865366` chips
becomes `165.3090909090909` (delta `+163.51871346622553`), exploitability
`82.65454545454546`, and `80/80`
combo columns change across 20 nodes. The v2 profile-1 to v3 profile-1
experiment remains unsupported: target made categories `5` and `7` have no
source rule, leaving `30/80` rows uncovered, with no hidden fallback and no
transferred certificate. The target solver profile has an exact certificate, but
it is not an equilibrium: its NashConv is `11.978816418136029` chips.

The bounded v4 source fixture
[`fixtures/solver-plo4-profile-rows-v4.json`](fixtures/solver-plo4-profile-rows-v4.json)
adds two profiles on boards `9h7h4h9s2c` and `8h6h3h8s4c` whose weighted ranges
cover made categories `2`, `5` and `7` in both seats. Two new experiments from
v4 profiles to v3 profile-1 close the coverage gap: both complete transferred
policies are certified on the exact target tree, with NashConv
`33.373134328358205` (delta `+21.394317910222178`) and
`28.716417910447763` (delta `+16.737601492311732`), `80/80` changed combo
columns each. All three supported transfers are worse than their target
reference; the v1-to-v3 transfer now has NashConv `165.3090909090909` (delta
`+163.51871346622553`). These are equilibrium metrics, not fixed-opponent EV
loss. The recorded report is
[`results/solver-complete-policy-transfer-plo4-v1.json`](results/solver-complete-policy-transfer-plo4-v1.json).
The v4 source rows report is
[`results/solver-profile-rows-plo4-v4.json`](results/solver-profile-rows-plo4-v4.json).
The certified conclusions are conditional on the declared hash-bound action
mappings; independent semantic review of those cross-context mappings remains
pending.

## Solver-resolved PLO4 profiles on a multi-size raise tree (#555)

`solver_profiles.py` drives the existing `pe-plo4-lane-a` solver and
`pe-plo4-certify` exact best-response certifier without adding a solver engine
or runtime dependency. The versioned fixture
[`fixtures/solver-plo4-profiles-v1.json`](fixtures/solver-plo4-profiles-v1.json)
declares two weighted PLO4 river profiles on the tree family
`plo4-river-multi-size-raise-v1`, distinct from the legacy
`plo4-river-fold-call-v1` family. Each profile uses a distinct board and
weighted range pair, pot `20` or `30`, stack `80` or `100`, big blind `2`, bet
sizes `0.5` and `1`, and raise size `1`.

For each declared profile the adapter:

1. runs `pe-plo4-lane-a --tree-manifest ... --frozen-strategy ...` with DCFR
   to solve the game and write the tree manifest and frozen average profile;
2. validates the manifest structure, range hashes, tree/rank/action identity,
   profile rows and normalization, and independently recomputes the canonical
   `pe-plo4-frozen-strategy/v1` strategy hash from the profile content;
3. certifies the solver profile with `pe-plo4-certify` on the exact same tree
   and ranges;
4. derives a deterministic per-combo argmax policy (highest probability, ties
   to the lowest action index), writes its canonical hash, and certifies it on
   the identical tree and ranges;
5. reports exact NashConv, exploitability and per-player BR gaps for both
   policies, the paired simplified-minus-source delta, and descriptive
   min/max/mean across the declared profiles.

```sh
python3 research/strategy_generalization/solver_profiles.py \
  research/strategy_generalization/fixtures/solver-plo4-profiles-v1.json \
  --lane-a build/macos/tools/pe-plo4-lane-a \
  --certify build/macos/tools/pe-plo4-certify \
  --output research/strategy_generalization/results/solver-profiles-plo4-v1.json
python3 tests/test_strategy_solver_profiles.py
```

The recorded report is
[`results/solver-profiles-plo4-v1.json`](results/solver-profiles-plo4-v1.json).
Both trees have 33 nodes, 12 decision nodes, 21 terminal nodes and at most 3
legal actions, with multiple bet actions and raise actions. Both source
profiles and both argmax profiles are certified and converged. Their boards and
measured NashConv values in chips are:

| Profile | Board | Source | Argmax | Paired delta |
|---------|-------|--------|--------|--------------|
| `plo4-solver-multi-size-0` | `Ks9d4c2hTs` | `5.935536083849741` | `7.0588235294117645` | `+1.1232874455620232` |
| `plo4-solver-multi-size-1` | `AhQd8s6c4h` | `3.6579170150384224` | `11.538461538461538` | `+7.880544523423116` |

Across the two profiles, source NashConv ranges from `3.6579170150384224` to
`5.935536083849741` (mean `4.796726549444082`); argmax NashConv ranges from
`7.0588235294117645` to `11.538461538461538` (mean `9.29864253393665`); and
the paired delta ranges from `1.1232874455620232` to `7.880544523423116`
(mean `4.50191598449257`). The argmax simplification is worse in 2 profiles,
better in 0 and tied in 0; the maximum solve-versus-certificate NashConv
difference is `8.88e-16` chips. These are exact results for the declared
finite trees, boards and weighted ranges, not a confidence interval,
population estimate, or proof about other trees or games. The argmax profile
is not a compact scorecard rule.

## Solver-profile rows for rule/scorecard fitting (#555)

`solver_profile_rows.py` exports the solver-resolved PLO4 river profiles from
`fixtures/solver-plo4-profiles-v1.json`,
`fixtures/solver-plo4-profile-rows-v2.json`,
`fixtures/solver-plo4-profile-rows-v3.json` and
`fixtures/solver-plo4-profile-rows-v4.json` as versioned strategy-analysis CSV
files and runs the existing C `pe-strategy-rules` fitting pipeline on them. It
reuses the `pe-plo4-lane-a` solve and `pe-plo4-certify` exact certification
contracts, adds no solver engine or runtime dependency, and computes exact
per-decision reach weights and conditional action EVs independently in Python.

For each declared profile the adapter solves and certifies the tree, checks
that both recomputed exact policy values match the certificate
within tolerance, then exports one `pe-strategy-context/v1` CSV sidecar and one
`pe-strategy-rule-rows/v1` CSV row file per decision node. Context rows have the
23 required columns and canonical SHA-256 hashes; row files have hand masks,
normalized reach weights, frozen action probabilities and conditional action
EVs. The EV provenance equals the SHA-256 of the exported rows CSV bytes. Each
node is passed to `pe-strategy-rules`: two-action nodes use scorecard learning
with the `made` hand-feature dimension and its distinct combo keys, and
nodes with three or more actions use mixed distribution rule extraction on the
same dimension.

```sh
for family in v1 v2 v3 v4; do
  fixture=research/strategy_generalization/fixtures/solver-plo4-profiles-v1.json
  if [ "$family" = v2 ]; then
    fixture=research/strategy_generalization/fixtures/solver-plo4-profile-rows-v2.json
  fi
  if [ "$family" = v3 ]; then
    fixture=research/strategy_generalization/fixtures/solver-plo4-profile-rows-v3.json
  fi
  if [ "$family" = v4 ]; then
    fixture=research/strategy_generalization/fixtures/solver-plo4-profile-rows-v4.json
  fi
  python3 research/strategy_generalization/solver_profile_rows.py \
    "$fixture" \
    --lane-a build/macos/tools/pe-plo4-lane-a \
    --certify build/macos/tools/pe-plo4-certify \
    --strategy-rules build/macos/tools/pe-strategy-rules \
    --output "research/strategy_generalization/results/solver-profile-rows-plo4-$family.json"
done
python3 tests/test_strategy_solver_profile_rows.py
```

The recorded report is
[`results/solver-profile-rows-plo4-v1.json`](results/solver-profile-rows-plo4-v1.json).
Each profile has 12 decision nodes (8 with three actions and 4 with two
actions), 4 rows per node and 48 exported rows; all 24 decision contexts have
distinct hashes. Certified and recomputed policy values in chips are
`3.277522931340207`, `16.722477068659792` for
`plo4-solver-multi-size-0` and `10.977439717911867`, `19.022560282088133` for
`plo4-solver-multi-size-1`; the maximum absolute recomputation difference from
the certificate is `8.881784197001252e-16` chips. All 8 scorecard searches are
complete with validated models and `ev_coverage` `1.0`; all 16 mixed rule
extractions are complete, cover all 4 rows each and produce 44 qualifying
rules in total. These are descriptive same-row fits using only the `made`
feature dimension; they give no population or held-out claim. Complete
fitted policies are certified separately by `solver_policy_certification.py`
below.

The second fixture
[`fixtures/solver-plo4-profile-rows-v2.json`](fixtures/solver-plo4-profile-rows-v2.json)
tests a distinct tree family `plo4-river-mixed-sizes-v1` (bet sizes `0.25` and
`0.75`, raise size `0.5`) with boards `Qd7h5c3sJd`, `Tc6s6h4d2c` and
`Jh8d4s3cKd`, pots `36`, `48` and `40`, and stacks `120`, `160` and `140`.
All three trees have 45 nodes, 16 decision nodes (12 with three actions and 4
with two actions), 29 terminal nodes and at most 3 actions. Its recorded
report is
[`results/solver-profile-rows-plo4-v2.json`](results/solver-profile-rows-plo4-v2.json):
48 decision nodes and 192 rows across three profiles, all 16 contexts per
profile distinct, all 12 scorecard searches complete with validated models and
`ev_coverage` `1.0`, all 36 mixed rule extractions complete with 84
qualifying rules, and maximum policy-value recomputation difference
`7.105427357601002e-15` chips. Certified policy values in chips are
`29.02524490339683`, `6.974755096603169` for `plo4-solver-mixed-sizes-0`,
`5.794766181321208`, `42.20523381867879` for `plo4-solver-mixed-sizes-1`,
and `17.6104489506256`, `22.3895510493744` for `plo4-solver-mixed-sizes-2`.
The fits remain descriptive and make no population or held-out claim.

The third fixture
[`fixtures/solver-plo4-profile-rows-v3.json`](fixtures/solver-plo4-profile-rows-v3.json)
declares two independent target profiles on a distinct tree family
`plo4-river-two-raise-sizes-v1` with bet sizes `0.5` and `1.0` and raise sizes
`0.5` and `1.0`, distinct from the v1/v2 families. Its boards `Ah9d7s5c2h` and
`KdKsTd8h3d`, pots `44` and `52`, stacks `150` and `170`, and weighted
four-combo range pairs are disjoint from all v1/v2 profiles. Both trees have
57 nodes, 20 decision nodes (8 with two, 8 with three and 4 with four
actions), 37 terminal nodes and at most 4 actions. The recorded report is
[`results/solver-profile-rows-plo4-v3.json`](results/solver-profile-rows-plo4-v3.json):
40 decision nodes and 160 rows, all 20 contexts per profile distinct, all 16
scorecard searches complete with validated models and `ev_coverage` `1.0`, all
24 mixed rule extractions complete with 60 qualifying rules, and maximum
policy-value recomputation difference `1.4210854715202004e-14` chips.
Certified policy values in chips are `44.80068972427431`,
`-0.8006897242742986` for `plo4-solver-two-raise-0` and `42.686160611022295`,
`9.313839388977707` for `plo4-solver-two-raise-1`. These profiles serve as
independent targets in four cross-fixture transfer pairs in the v1/v2/v3
transfer plan.

The fourth fixture
[`fixtures/solver-plo4-profile-rows-v4.json`](fixtures/solver-plo4-profile-rows-v4.json)
is a bounded source fixture on the same declared tree family with new boards
`9h7h4h9s2c` and `8h6h3h8s4c`, pots `56` and `60`, stacks `180` and `190`, and
weighted four-combo ranges whose made categories include `2`, `5` and `7` in
both seats. The recorded report is
[`results/solver-profile-rows-plo4-v4.json`](results/solver-profile-rows-plo4-v4.json):
40 decision nodes and 160 rows, all 20 contexts per profile distinct, all 16
scorecard searches complete with validated models and `ev_coverage` `1.0`, all
24 mixed rule extractions complete with 84 qualifying rules, and maximum
policy-value recomputation difference `7.105427357601002e-15` chips. Certified
policy values in chips are `28.600824856962394`, `27.3991751430376` for
`plo4-solver-flush-quads-0` and `25.540974127783418`, `34.459025872216586` for
`plo4-solver-flush-quads-1`; certified source NashConv is `6.318258853713996`
and `4.939045172792341`. The two profiles supply the complete-policy transfer
experiments that cover target categories `5` and `7`.

## Exact certification of fitted PLO4 policies (#555)

`solver_policy_certification.py` converts the scorecard and mixed-rule
artifacts fitted on solver-profile rows into one complete
`pe-plo4-frozen-strategy/v1` policy per profile, then certifies it with the
existing exact `pe-plo4-certify` tool on the same tree and ranges. Two-action
nodes apply the validated integer scorecard points, threshold and action
mapping; nodes with three or more actions apply the first matching qualifying
rule with the most predicate dimensions and its measured action distribution.
Any uncovered row makes the conversion fail, with no hidden source-policy
fallback. The reconstructed profile uses `averaging` `declared`, validates all
probability vectors and recomputes its canonical `strategy_hash`.

```sh
for family in v1 v2 v3; do
  fixture=research/strategy_generalization/fixtures/solver-plo4-profiles-v1.json
  if [ "$family" = v2 ]; then
    fixture=research/strategy_generalization/fixtures/solver-plo4-profile-rows-v2.json
  fi
  if [ "$family" = v3 ]; then
    fixture=research/strategy_generalization/fixtures/solver-plo4-profile-rows-v3.json
  fi
  python3 research/strategy_generalization/solver_policy_certification.py \
    "$fixture" \
    --lane-a build/macos/tools/pe-plo4-lane-a \
    --certify build/macos/tools/pe-plo4-certify \
    --strategy-rules build/macos/tools/pe-strategy-rules \
    --output "research/strategy_generalization/results/solver-policy-certification-plo4-$family.json"
done
python3 tests/test_strategy_solver_policy_certification.py
```

The recorded reports are
[`results/solver-policy-certification-plo4-v1.json`](results/solver-policy-certification-plo4-v1.json),
[`results/solver-policy-certification-plo4-v2.json`](results/solver-policy-certification-plo4-v2.json)
and
[`results/solver-policy-certification-plo4-v3.json`](results/solver-policy-certification-plo4-v3.json).
All 7 fitted profiles are certified and converged on the exact source trees.
All fit nodes are complete and all rows are covered. After correcting the
seat-relative conditional-EV exporter and regenerating reports, six fitted
profiles have higher NashConv and one is lower. The v1, v2 and v3 reports
jointly cover seven profiles; the v3 certification JSON alone contains its
two v3 profiles. Corrected per-profile values and before/after differences
are in [`numerical-correction-report.md`](numerical-correction-report.md).
Certification is exact on declared trees only and does not establish
population validity or transfer beyond these fixtures.

## Recorded LLM candidate replay (#555)

`llm_candidate_replay.py` replays versioned recorded candidate proposals
offline. It has no model client, makes no live calls and adds no runtime
dependency. The versioned fixture
[`fixtures/llm-proposals-replay-v1.json`](fixtures/llm-proposals-replay-v1.json)
declares one frozen PLO4 river context, allowlisted features
(`made_hand_score`, `blocker_strength`), a shared budget (`max_rules` `2`,
`max_features` `1`), separate training and held-out rows, and ten recorded mock
runs with one model ID and prompt version, distinct seeds, license, token,
latency and cost metadata, and a canonical `candidate_sha256`.

For each run the adapter checks the candidate content hash, validates the typed
grammar against the allowlist, exact context and legal actions, enforces the
shared rule/feature budget, preserves abstaining runs, recomputes every metric
from the held-out rows, and flags false or unsupported claims. Rejection
reasons are explicit: `fabricated_feature`, `illegal_action`,
`missing_or_mismatched_context`, `contradictory_predicates`,
`unbounded_program`, `provenance_mismatch` and `malformed_candidate`.

Deterministic baselines on the same held-out rows are `uniform_legal_action`,
`lowest_action_id` and a constant action selected by training conditional EV.
Each evaluated run also reports paired baseline regret on exactly its own
positive-reach, non-abstained rows. This exposes differences caused by selective
coverage. The GO/NO-GO gate still requires the declared baseline coverage.
The report includes a GO/NO-GO decision: GO only if at least one evaluated
proposal covers at least the best baseline coverage, has local regret strictly
below every deterministic baseline, and has no false or unsupported claims.

```sh
python3 research/strategy_generalization/llm_candidate_replay.py \
  research/strategy_generalization/fixtures/llm-proposals-replay-v1.json \
  --output research/strategy_generalization/results/llm-proposals-replay-v1.json
python3 tests/test_strategy_llm_candidate_replay.py
```

The recorded result is
[`results/llm-proposals-replay-v1.json`](results/llm-proposals-replay-v1.json).
Of ten runs, 2 are evaluated, 1 abstains and 7 are rejected, with each
rejection reason occurring once. The accurate proposal has coverage `0.8` and
local regret `2.5`; the partial proposal has coverage `0.6` and recomputed
local regret `10/3`, while its claimed `3.0` is a false claim and its
`certificate` claim is unsupported. Deterministic baselines have local regret
`2.2` (uniform), `3.2` (lowest action ID) and `1.2` (training-selected constant
action `1`, coverage `1.0`). No evaluated proposal beats `1.2` at full
coverage, so the published decision is **NO-GO**. These are recorded mock runs,
not live model results.

## Scope and trust boundary

These research tools provide provenance, leakage controls, typed mock
candidate replay, and finite-fixture local metrics. They do not claim
out-of-domain poker performance or certify a complete strategy. Production
results must be recomputed by the deterministic solver evaluator for the exact
game and action mapping. Incompatible contexts remain unsupported. Reports
must not treat candidate-supplied certificates or numerical claims as evidence.

This study reports synthetic in-domain rows, three exact PLO4 BR fixtures,
nine solver-resolved PLO4 profiles across three declared tree families and
nine boards in four fixtures, with exact source, argmax and complete
fitted-policy certification on seven profiles and a bounded v4 source fixture
covering made categories `5` and `7`, held-out context transfer only through
an explicit hash-bound action mapping on real solver-profile rows and the
synthetic fixture, complete transferred target-policy certification with exact
BR/NashConv on three supported v3 target transfers and explicit rejection of
one uncovered v2-source experiment, unsupported incompatible contexts,
uncertainty limits, and an offline recorded-proposal LLM replay with a NO-GO
decision. It does not complete issue #555: fitted policies remain worse
than their source on these finite fixtures, tree families beyond the bounded
fold/call, multi-size raise, mixed sizes and two-raise-size fixtures are not
covered, the blocker-ablation fixture remains synthetic, transfer covers target pairs in v1 (three), v2 (five) and v3 (four cross-fixture
pairs) with both acting seats in each target fixture, and the replay covers
recorded mock proposals rather than a real-model experiment. Run
`ctest -R pe_strategy_generalization_bounded_study` to reproduce the C fixture
and composite report in the build tree.

## Matched fixed-opponent attribution and full-profile robustness (#704)

PR #704 adds target-fitted weighted made-category argmax using the candidate
generator and deterministic tie-breaking from #700. Because this arm is fitted
and evaluated on the target rows, it is an in-sample diagnostic control, not
held-out generalization evidence.

The bounded PLO4 target has ten one-seat fixed-opponent EV results. Each
composition replaces one seat while the other seat remains the frozen target
solver; the two seat values are not one joint profile.

| Policy | Seat 0 EV | Seat 1 EV |
|---|---:|---:|
| Target solver | 42.6861606110 | 9.3138393890 |
| Target mixed fit | 42.4053422896 | 9.7854186106 |
| Target category argmax | 45.9530791099 | 18.0257373082 |
| Identity source transfer | 45.9530791099 | 15.9110521215 |
| Certified source transfer | 45.9530791099 | 15.9110521215 |

Matched decomposition for target-category argmax versus source transfer is:

| Seat | Simplification loss | Additional transfer loss | Total loss |
|---|---:|---:|---:|
| 0 | -3.2669184989 | 0.0000000000 | -3.2669184989 |
| 1 | -8.7118979192 | +2.1146851867 | -6.5972127326 |

The mixed-fit-to-transfer deltas (`-3.54773682`, `-6.12563351` chips) are
cross-family comparisons. They must not be interpreted as the additional
transfer loss in the category-argmax family.

Complete-profile certificates provide a separate equilibrium robustness view.
Rows below show profile value, exact best-response values and gaps, then
NashConv and exploitability, all in chips:

| Complete profile | Profile EV (seat 0, seat 1) | BR EV (seat 0, seat 1) | BR gaps (seat 0, seat 1) | NashConv | Exploitability |
|---|---:|---:|---:|---:|---:|
| Target solver | (42.6861606110, 9.3138393890) | (45.9530791099, 18.0257373082) | (3.2669184989, 8.7118979192) | 11.9788164181 | 5.9894082091 |
| Target mixed fit | (41.7764461217, 10.2235538783) | (47.2987849780, 18.9213322000) | (5.5223388563, 8.6977783217) | 14.2201171780 | 7.1100585890 |
| Target category argmax | (30.2686567164, 21.7313432836) | (52.0000000000, 25.6119402985) | (21.7313432836, 3.8805970149) | 25.6119402985 | 12.8059701493 |
| Identity source transfer | (30.2686567164, 21.7313432836) | (59.7611940299, 25.6119402985) | (29.4925373134, 3.8805970149) | 33.3731343284 | 16.6865671642 |
| Certified source transfer | (30.2686567164, 21.7313432836) | (59.7611940299, 25.6119402985) | (29.4925373134, 3.8805970149) | 33.3731343284 | 16.6865671642 |

An independent exact compatible-hand best-response traversal matches the native
certificates within `1.5e-14` chips. On this fixture only, target category
argmax attains each seat's exact best response against the frozen target
opponent; this does not establish a general category-argmax property. The
target-category argmax has higher fixed-opponent EV than the target solver for
both seats while its complete-profile NashConv is higher (`25.61194` versus
`11.97882`), illustrating why economic EV and equilibrium robustness are
different quantities.

The canonical #700 resolver regenerated the complete v4-profile0 to
v3-profile1 transfer. Its certified policy hash is
`sha256:c91600ea453419b36c5089f9cf2c59549f0d9f2f0f5957c32ba751c284f02bec`,
with NashConv `33.3731343284` chips. Identity and certified mappings differ at
node 15, which has zero reach in this composition. These are bounded results
for one board/range/tree and one source-target pair. See the corrected blocker
and robustness protocol below; real-card solver-derived two-street PLO4 root
evaluation remains unsupported.

## Corrected blocker and opponent-model evidence (#708)

The fixed-opponent blocker adapter verifies supplied combo weights against the
native range hash and includes the acting opponent's prior path reach when
conditioning a later decision. It reconstructs all 80 conditioned rows; the
previous formula disagreed on 57 rows, maximum error `0.3298980369`. The
correction is tested against an independent path-reach traversal. The
independent PLO4 test oracle separately enumerates two private and three board
cards and checks selected cases, suit/card-order invariance and seat payoff
perspective.

The blocker tests and native certificate scripts below are in follow-up
[#708](https://github.com/jejellyroll-fr/poker-eval/pull/708). Reproduce them
from its pinned revision in a separate worktree:

```sh
git worktree add --detach /tmp/poker-555-blocker-reproduction 9b20e560ec1f6a634538c6ea286eaae4cf4538d0
cd /tmp/poker-555-blocker-reproduction
```

Reproduce the local research tests:

```sh
python3 -m pytest -q tests/test_blocker_context_reconstruction.py \
  tests/test_solver_blocker_ablation.py tests/test_opponent_robustness.py \
  tests/test_independent_plo4_oracle.py
ruff check research/strategy_generalization/blocker_context_reconstruction.py \
  research/strategy_generalization/solver_blocker_ablation.py \
  research/strategy_generalization/opponent_robustness.py \
  research/strategy_generalization/independent_plo4_oracle.py
```

Rebuild and reproduce the native A–D ablation certificates for both hero seats:

```sh
cmake --preset release -B build-economic
cmake --build build-economic --target pe-plo4-certify -j 8
PE_PLO4_CERTIFY=build-economic/tools/pe-plo4-certify \
  bash research/strategy_generalization/certify_solver_blocker_ablation.sh
python3 research/strategy_generalization/verify_native_blocker_certificates.py
```

The v4 blocker report scores a finite uniform proxy over eight opponent models;
it is not a population prior. B remains unsupported as a population-aware
policy. The passive synthetic opponent reverses target argmax and transfer
ranking; native certification covers 24 original candidate/model combinations.
Inspect `results/fixed-opponent-plo4-v1/solver-blocker-ablation-v4.json`,
`results/fixed-opponent-plo4-v1/native-blocker-ablation-certification-v1.json`,
and `results/opponent-robustness-v1.json`.
## Fixed-opponent PLO4 root EV and matched transfer attribution (#555)

[`fixed-opponent-root-ev.md`](fixed-opponent-root-ev.md) documents a bounded
v4-to-v3 river comparison with five complete policies: target solver, target
mixed fit, target-fitted weighted made-category argmax, identity source-row
argmax, and certified source-row argmax. Ten seat-replacement root-EV vectors
are recorded in
[`results/fixed-opponent-plo4-v1/fixed-opponent-root-ev-plo4-v2.json`](results/fixed-opponent-plo4-v1/fixed-opponent-root-ev-plo4-v2.json).
Each run replaces one seat while the opponent retains the target solver
policy; the two seats are separate compositions.

The target-fitted argmax reuses `solver_profile_transfer.build_source_candidate`
for the same weighted category aggregation, action scoring, and tie-breaking
as the source transfer. It is an in-sample diagnostic control. Matched
additional transfer loss is `0` chips for seat 0 and `+2.1146851867` chips for
seat 1. The earlier comparison to target mixed-fit scores is cross-family and
is reported separately. Both identity and certified mapping distributions
cover 20 nodes and 80 combos; their root EVs agree in this fixture because
node 15 has zero compatible joint reach under the measured compositions.

The five complete policies and their native certificate plus independent
root/best-response reconstruction are indexed by
[`five-complete-profile-certificates-v1.json`](results/fixed-opponent-plo4-v1/five-complete-profile-certificates-v1.json).
Full-profile NashConv is `11.9788164181` chips for the target solver,
`14.2201171780` for target mixed fit, `25.6119402985` for target category
argmax, and `33.3731343284` for both transferred mappings. This is distinct
from the one-seat fixed-opponent EV results. Neither "solver" profile has
converged (target NashConv `11.9788164181`, v4 source `6.3182588537` chips): the
production CFR lane ignores the declared combo weights, so no solver profile
here is an equilibrium or an optimal reference. All values are bounded to the
specified tree, weighted ranges and policy family; no population claim
follows.
# Exact v2.1 combo profile binding

`bind_v21_combo_profile_rows.py` accepts a producer-supplied root profile only
when it includes the explicit `combo_columns` permutation (`cards_mask` plus
`source_column`) and one action-probability vector per source column. The
adapter checks that the masks exactly cover the frozen development hero range,
the actor, first-to-act seat, board, action history, root, tree, action map and weighted ranges
match the frozen context, and the ordered native actions and normalized
vectors are valid. It emits rows sorted by `cards_mask` while retaining each
original source column and the fixture, range, tree and action map hashes.

Example:

```sh
python research/strategy_generalization/bind_v21_combo_profile_rows.py \
  --source-profile /path/to/producer-profile.json \
  --context-id development-example \
  --output /path/to/bound-profile.json
```

This adapter cannot recover combo identities missing from an existing profile.
It does not alter frozen v2 donor or fallback files and does not compute EV.
Profiles without explicit combo order remain unavailable to candidate
composition.

The offline LLM replay rejects identical exported rows across training and
held-out sets, including partial overlaps and reordered objects. This check
cannot identify suit isomorphs or shared trajectories. Use the grouped
campaign split manifest for grouping those identities.

## Grouped replay split validation

The optional `pe-strategy-generalization-llm-replay-fixture/v2` fixture adds
an embedded `split_campaign` using the existing campaign schema. Each row
contains `split_identity` with `game_context_sha256`, `tree_family`,
`board_isomorphism_class`, `range_family` and `trajectory_id`. Each campaign
case's `rows_sha256` is the canonical JSON hash of that complete row.
The replay rebuilds the grouped split, requires all training and test rows
to match their assigned cases, and excludes validation rows from evaluation.
Shared identities are grouped transitively. The report records the campaign
digest and validation-row count. These identities must be derived and frozen
by the dataset producer before fitting. The replay verifies their consistency
and grouping, without independently proving poker isomorphism or provenance.
Version 1 remains available for historical synthetic replay only.

### Historical profile reproduction

The issue 555 published profiles were trained with unweighted root priors.
The reproduction runner explicitly uses `--training-priors legacy-unweighted`
when exporting those profiles. New `pe-plo4-lane-a` solves default to weighted
training. Exact certification continues to use the declared range weights in
both modes. The legacy mode is limited to non-adaptive frozen-profile exports.
