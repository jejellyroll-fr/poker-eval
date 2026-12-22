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
action IDs. Each policy is a complete map from each decision node owned by
that seat to a normalized action probability vector aligned to those IDs.
Incomplete policy maps fail closed.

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

The checked-in v4 row export and complete-transfer report do not retain the
complete per-combo fitted/transfer policy documents after their temporary
certification run. The current environment also has no `pe-plo4-lane-a`,
`pe-plo4-certify`, or `pe-strategy-rules` executable under this worktree's
`build/bin`. Therefore this branch cannot produce defensible paired PLO4 EV
numbers for original solver policy, target-fit policy, identity transfer,
certified mapping transfer, or deterministic baseline. A future numerical run
needs those three native executables plus a persisted, hash-bound target tree
manifest and complete policy documents for each candidate. The existing
`solver_profile_rows` and `solver_complete_policy_transfer` adapters can
produce the policy documents during their temporary run; preserving them as
explicit output artifacts is the remaining integration step. The certified
mapping transfer must retain its per-seat source-node map when constructing
the candidate policy.

## Reproducibility

```sh
rtk pytest -q tests/test_fixed_opponent_ev.py
```

The small exhaustive oracle independently enumerates all chance and action
path products and checks root EV plus terminal reach against the recursive
evaluator. It also checks that changing the target policy changes reach at a
later opponent node, and that negative signed losses are preserved.
