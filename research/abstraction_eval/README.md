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
