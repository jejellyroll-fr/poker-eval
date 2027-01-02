# Versioned abstraction policies

The existing `pe_abstraction_ops_t` remains the training, persistence and
lookup port. The policy IDs and serialized model format are unchanged.
`pe_abstraction_policy_plan_t` describes the effective card, board and action
choices using version 1. Resolve a plan before training, or call
`pe_abstraction_train_plan` directly. Read it back with
`pe_abstraction_model_plan`. Model identity also includes the fingerprint
and provenance returned by `pe_abstraction_model_info`.

| Cards | Board | Actions | Existing policy ID |
| --- | --- | --- | --- |
| Identity | Exact | Exact | 1 |
| Suit orbits | Exact | Exact | 3 |
| EHS/EHS2 | Exact | Exact | 2 |
| EHS/EHS2 | Texture | Exact | 0 |

Texture requires a nonzero supported `pe_texture_filter_level_t`. Other
combinations and unknown versions are rejected. The port exposes a texture
identifier for consumers to include in their information-set keys. It does
not rewrite the game tree or payoff. Action abstraction remains unsupported
by this port. A legacy policy 0 model with its texture filter disabled
reports the effective exact-board plan. Its original ID and fingerprint
remain available in model metadata.

Models are trained for one board and street. To map later streets, train
separate compatible models and use `pe_abstraction_lift_hands` or
`pe_abstraction_lift_strategy` with explicit hand and reach coverage.
For independently constructed action lists, use
`pe_abstraction_lift_strategy_checked` with stable action IDs in column order.
It rejects differing rules and mismatched or duplicate action IDs.
These operations do not establish payoff equivalence. Cross-rule mapping
is restricted to identity policies with the same deck and hole-card count.
The descriptor's street mask lists supported streets, while the model
metadata's street mask identifies its trained street.

## Inspect a mapping before lifting a strategy

`pe_abstraction_crosswalk` summarizes the validated `lift_hands` correspondence
as sorted source/target bucket pairs with hand counts and total reach weight.
Pass NULL and zero capacity to obtain the required entry count, then allocate
that many entries and call again. Repeated hands and zero-weight hands remain
in the counts. Weights must be finite and nonnegative. Invalid input, overflow
or insufficient capacity leaves the output and required count unchanged.
The summary can expose bucket splits and merges for the supplied range. It
does not establish coverage of unprovided hands or equivalence of payoffs.

Strategy lifting computes a running reach-weighted mean. This preserves
representable probabilities when individual reach-times-probability products
would underflow. An overflowing total reach still rejects the operation
without changing the output buffers.

Suit orbits preserve the board under suit permutations. They are lossless
for the card representation under that symmetry. A full game is symmetric
only when its ranges, chance, payoffs and action rules also respect those
permutations. An asymmetric range or policy can invalidate a lossless-game
claim. EHS and texture merging are lossy. Neither bucket count nor a shared
policy name establishes equivalence with another implementation.

## Compare on a fixed game

```sh
cmake --build build --target pe-abstraction-policy-tradeoff
build/tools/pe-abstraction-policy-tradeoff --lossy
```

The default command retains the v1 report. The opt-in v2 JSON lines report
adds EHS and texture policies, model fingerprints, bucket distributions,
seed, training options, cache metrics and original-game best-response
quality. It uses a fixed PLO4 river, 32 weighted combos per seat and a
deterministic reference policy averaged within each bucket. The model
metrics are captured before the evaluation lookups. Preprocessing time
is machine-specific. The single-board fixture cannot measure texture
merging across boards or establish full-range scalability.

On one local arm64 run, identity, suit, EHS and EHS with texture used
5,000, 2,824, 1,064 and 1,064 combined model/policy bytes respectively.
Original-game exploitability was 18.197, 18.052, 18.558 and 18.558 chips
per hand. These results describe the fixed fixture and reference policy.
The grouped best response is reported separately from the original-game
best response. Use original-game quality and coverage when comparing
policies, and use the independent lifting experiment in
`research/abstraction_eval` for broader game comparisons.

## Select from measured policies

The multi-board report can be filtered with an explicit maximum increase in
original-game exploitability, expressed in percentage points of the pot.
An optional byte limit applies to the largest combined model and policy table
over all measured boards and seeds.

```sh
python3 -m benchmarks.solver.abstraction_policy_selection \
  benchmarks/baseline/pe_abstraction_multiboard_macos_arm64.json \
  --max-loss-pp 0.5 --max-bytes 5000
```

Each observation is compared with the identity projection on the same board.
Any board or seed exceeding the quality limit excludes the configuration.
Eligible configurations are ordered by peak bytes, then worst quality loss.
Byte counts must be nonnegative integers and the total must equal the model
and policy table counts. Invalid evidence is rejected before selection.
The sweep also requires identical hole-card, sample and iteration settings
across strength policies and boards. Each row's texture filter must match its
declared policy. This prevents a group of results from combining different
training procedures under one policy name.
The validator checks each board mask against the named fixture, and verifies
the game, range width, projection weighting and policy-table dimensions.
The identity reference must preserve its policy and original-game quality.
These checks establish internal consistency with the fixture contract.
They do not authenticate the binary or independently recompute the reported
best responses.
The output includes individual observations and rejection reasons. No policy
is selected if none meets the limits. The example limits are illustrative.
It also reports the non-dominated policies by peak bytes and worst observed
quality loss, including the boards and seeds responsible for that loss.
Equal measurements retain their separate policy identities. The frontier
respects the optional projection-lossless requirement and is calculated before
the numeric limits, so alternative budgets can be inspected.
These fixed synthetic projections do not measure trained solver quality or
cross-board texture merging. Validate those separately before deployment.

Add `--require-lossless-projection` to require preservation of the supplied
reference policy on every board and seed. The `lossless_suit` card mapping
can still change an asymmetric reference policy, so the selector checks the
measured projection error separately from the policy's card-lossiness label.
The v4 fixture uses a 100-chip pot. Validation checks the reported percentage
against the chip exploitability and checks the lossless flag against the
reported maximum projection error before selecting a policy.
Use `--max-projection-error 0.05` to limit the measured absolute action
probability error to 0.05 on every board and seed. The frontier also respects
this limit. It is independent of the exploitability and byte limits.

## Checked model loading

Use `pe_abstraction_load_checked` when restoring a model for a known game.
Supply the evaluator context, exact board, hole-card count and resolved policy
plan. An optional fingerprint pins the mapping as well. A mismatch or a
legacy file without provenance leaves the output NULL. The existing port's
`load` remains available for inspecting legacy models.

`pe_abstraction_model_matches` performs the same compatibility check on an
already loaded model. These checks cover model identity. The caller must
separately validate the game tree, payoffs and strategy checkpoint identity.

## Checking strength options when loading

`pe_abstraction_load_options_checked` checks the same board, context, plan and
optional fingerprint as `pe_abstraction_load_checked`, and also checks the
effective strength options. A null options pointer or zero fields select the
training defaults. The default hole-card count is two, so pass four explicitly
for PLO. The requested bucket count is capped by the engine limit and the
number of training hands. Seed, sample limits and iteration count must match.
For identity and suit policies, pass a null options pointer. A failed check
leaves the output model unchanged. `pe_abstraction_model_matches_options`
performs the same check on an existing model.

## Checking the training hand multiset

After checked loading, call `pe_abstraction_model_matches_hands` to compare
the supplied training hands with the stored multiset. The input order does not
matter. Identity models compare exact hands. Suit models compare canonical
orbit multiplicities, so suit-equivalent hands can replace one another.
The function rejects strength models because they do not retain training hands.
Use the plan and options checks separately for the evaluator and policy contract.
