# Original-game abstraction evaluation

This optional OpenSpiel runner evaluates a frozen strategy in both its source
game and a declared original game. It computes expected returns and per-player
NashConv improvements with OpenSpiel's best-response implementation. The
original-game evaluator receives the lifted policy but never uses the source
game's best response as its certificate.

The version 2 mapping manifest binds both OpenSpiel game names and their full
parameter dictionaries, then explicitly maps every original information state
to a source information state. Its `action_lift` rows map each legal original
action to a source action and provide weights that sum to one for each source
action.
This supports deterministic action translation and explicit splitting of an
abstract action across original actions. Missing information states, missing
actions, non-normalized policies, and incomplete support are errors; the runner
has no hidden uniform or off-tree fallback.

## Identity/lossless control

Generate a complete identity mapping for a game:

```sh
research/abstraction_eval/run.sh \
  --abstract-game kuhn_poker --original-game kuhn_poker \
  --write-identity-mapping /output/kuhn-identity.json
```

Then evaluate a strategy exported by a runner, for example:

```sh
research/abstraction_eval/run.sh \
  --abstract-game kuhn_poker --original-game kuhn_poker \
  --strategy /output/report.json --mapping /output/kuhn-identity.json
```

Reports include source and original expected returns, NashConv, each player's
improvement against best response, exploitability, mapping and strategy hashes,
coverage counts, and traversal costs. The signed difference between the two
NashConv values is diagnostic only; it is not a nonnegative abstraction-error
bound. The identity control requires identical OpenSpiel game names. For
lossy/action mappings, provide a reviewed manifest matching both exact game
names and all legal information sets/actions. PLO-specific estimates remain
unavailable unless their exact finite game and strategy adapter are supplied.

This is research tooling under `research/`; it adds no dependency or behavior
to the production hexagonal solver.

## Explicit continuations for added actions

For a restricted source tree, use `schema_version: 3` and
`mapping_type: explicit_continuation_v1`. Keep the game names and parameters
and provide a row for every original information set, including histories
reachable only after an action absent from the source. In a mapped row, an
added original action can have `abstract_action: null` and `weight: 0`.
All source actions must still be covered with weights summing to one.

An information set without a suitable source row can instead declare an
explicit continuation, for example

```json
{
  "player": 1,
  "original_information_state": "example-response",
  "fixed_policy": [
    {"action": 0, "probability": 0.25},
    {"action": 1, "probability": 0.75}
  ],
  "continuation_reason": "Response to the added opening bet"
}
```

The fixed policy must cover exactly the legal actions and sum to one. It
cannot also specify a source row or action lift. The report counts fixed
continuations and zero-mass unmapped actions, and local diagnostics identify
the continuation reason. The evaluator visits the original game for best
responses, including these histories. The declared continuation is part of
the evaluated profile. Its strategic suitability and equivalence of the
remaining game rules require separate validation. Version 2 mappings remain
available for direct translations.

Add `--continuation-diagnostics` to enumerate original-game information sets
after actions explicitly absent from the source mapping. The report lists
added actions, fixed continuations, profile reach and counterfactual reach
for each player. Counterfactual reach excludes that player's own earlier
action probabilities, so a branch with zero profile reach can still matter
to a unilateral best response. Sums across information sets are not
probabilities. The traversal uses the same `--max-nodes` limit as evaluation.
This diagnostic depends on explicit `abstract_action: null` declarations and
does not establish that the remaining game rules are equivalent.

Run the finite restricted-tree control with

```sh
python -m unittest research.abstraction_eval.test_explicit_continuations
```

## Frozen local action gaps

Add `--local-diagnostics` to an evaluation to report original information-set
action values, policy probabilities, counterfactual reach, on-policy reach,
and the local gain from changing only that action while keeping the
continuation frozen. Counterfactual reach includes chance and the other
player's policy, and excludes the acting player's own reach. A row with zero
counterfactual reach has no conditional value or gap. A row with zero
on-policy reach can still have a defined counterfactual value.

The reach-weighted local gaps can overlap along a path. Their sum is not a
global deviation certificate. Use the separately computed original-game
best response for global player improvements. The diagnostic requires
consistent own reach within each information set and rejects incomplete
policies, mappings and traversals beyond the node limit.

## Kuhn card-merge control

The synthetic source game merges the two lower private cards into one
information signal for both players. Deals, legal actions and terminal
payoffs remain those of Kuhn poker. The original-game evaluation retains
all three private cards. The pinned source strategy and mapping are in
`fixtures/kuhn_merge_v1`.

In an environment with the OpenSpiel research dependencies installed, run

```sh
python -m research.abstraction_eval.evaluate \
  --abstract-game research_kuhn_low_card --original-game kuhn_poker \
  --strategy research/abstraction_eval/fixtures/kuhn_merge_v1/strategy.json \
  --mapping research/abstraction_eval/fixtures/kuhn_merge_v1/mapping.json \
  --local-diagnostics --output /tmp/kuhn-merge-report.json
python -m research.abstraction_eval.kuhn_fixture \
  --iterations 200 --output-dir /tmp/kuhn-merge-regenerated
python -m unittest research.abstraction_eval.test_local_gaps -v
```

The pinned 200-iteration strategy gives source NashConv about 0.00541 and
original-game NashConv about 0.36206. Expected returns match under the
lift. Tests independently enumerate pure responses for both games and
compare each player's improvement to the OpenSpiel result. This finite
information-loss example is not a PLO certification. The signed difference
is a diagnostic and has no general nonnegative bound interpretation.

The mapping SHA-256 is
`e1784df1c2fd9c7a17fea89a7b5a61f45a8fbe4b6caefc59331d64415bb265fb`.
The strategy SHA-256 is
`da3baf68e3361aae049058ab9a18dee06da793d11a43c81428dc299039c8f5a5`.
