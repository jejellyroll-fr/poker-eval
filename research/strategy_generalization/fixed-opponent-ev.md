# Fixed-opponent root EV interface

`fixed_opponent_ev.py` defines the bounded root-value comparison contract for
the #555 PLO4 river work. `evaluate_complete_profile(tree, policies)` evaluates
both seats and recomputes reach from the root for every complete profile.
`fixed_opponent_comparison(tree, target_seat, opponent_policy, candidates)`
holds the other seat's complete policy fixed while swapping the target seat's
complete policy. It reports one target-seat root EV per candidate and the
signed decomposition

```text
simplification_loss = EV(reference) - EV(target_fit)
additional_transfer_loss = EV(target_fit) - EV(transfer)
total_loss = EV(reference) - EV(transfer)
```

Losses retain their signs. The output explicitly excludes NashConv and local
regret because those are different quantities. It records per-candidate node
reach to make reach changes visible.

## Tree and policy contract

Tree JSON uses schema `pe-fixed-opponent-tree/v1` and contains `root` plus a
`nodes` array. Nodes are terminals with two finite utilities, chance nodes with
normalized outcome probabilities, or decision nodes with a seat and ordered
action IDs. Nodes may be shared (a finite acyclic graph), but every node must be
reachable from the root. Each policy is a complete map from each decision node owned by
that seat to a normalized action probability vector aligned to those IDs.
Incomplete policy maps fail closed, and so do values or losses that are not
finite.

The module has no notion of information sets: each decision node carries its own
policy row. An adapter must give every node of one information set the same row,
otherwise a policy can condition on cards that its player cannot see.

For PLO4, the adapter must materialize the full target tree with terminal
payoffs under the declared board, weighted ranges, pot/stack/rake rules, and
full frozen profile matrices for both seats. Alternatively, the native solver
can accept each profile document and return the fixed-opponent expected value
after traversing the original game. Exported `solver-profile-rows` values are
not enough: they aggregate opponent hands at each node, and their conditional
action EVs assume the original downstream policy. Reusing them after changing
policy would keep stale reach and stale Q values. This module does not attempt
either reconstruction from aggregates and does not add a PLO betting engine.

## Current run blocker

The three native executables are buildable from source in an isolated Release
worktree with `cmake --preset release -B build-economic` followed by
`cmake --build build-economic --target pe-plo4-lane-a pe-plo4-certify
pe-strategy-rules -j 8`. At #699 head `ac80cc14`, that build completed all
344 steps. `pe-plo4-certify` accepts a tree manifest and frozen-strategy
document and returns policy values for both seats. The remaining limitation is
artifact capture and composition: `solver_profile_rows` and
`solver_complete_policy_transfer` create complete profile documents inside
temporary directories and discard them. Paired PLO4 fixed-opponent values
therefore still require hash-bound source/target manifests and full source,
target-fit and transferred profile documents. For a one-seat comparison, the
candidate policy must be combined with the target solver policy for the
opposing seat before invoking the certifier. The certified transfer must use
its per-seat source-node map. No paired numerical values are emitted here.

## Reproducibility

```sh
python3 -m pytest -q tests/test_fixed_opponent_ev.py
```

The small exhaustive oracle independently enumerates all chance and action
path products and checks root EV plus terminal reach against the bottom-up
evaluator. It also checks that changing the target policy changes reach at a
later opponent node, and that negative signed losses are preserved. A second
oracle in exact rational arithmetic covers 200 seeded random games with shared
nodes, both seats and payoffs that are not zero-sum.
