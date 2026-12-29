# Heads-up river preflight

`pe_river_preflight` builds bounded betting metadata for NLHE or PLO4 river
spots. It never creates a solver, allocates value arrays or writes checkpoints.
CLI and Studio callers can share the report and pass the same resolved plan,
betting parameters and combo counts that they intend to use for the solve.
Runtime memory enforcement remains independent of the estimate. Full-tree
solves check held storage and reported adapter memory after each completed
iteration and stop with `PE_STOP_MEMORY_BUDGET` when the budget is exceeded.
The completed state remains available. This boundary check does not prevent
temporary allocations within an iteration or measure process RSS.

The tree is limited to 256 nodes and 32 levels. A smaller `max_nodes` can be
specified. A tree that cannot be completed within the limit is indeterminate.
Requested opening and eligible raise sizes that collapse onto the same action or are illegal also
produce an indeterminate result. Legal actions at later nodes follow the
betting rules, stack limits and rounding configured for the tree.
The hash identifies the betting tree and model. Actions and combo-weighted
slots are exact for the constructed tree. `plan` contains the existing
rectangular storage and scratch estimate, which can differ from actual storage
capacity and process RSS. The preflight accounts for minimum storage capacity
and hash-map sizing. Mixed and adaptive precision currently yield an indeterminate
result. The estimate is not a certified upper bound. The additional
thread scratch, locked strategy, terminal and device allocations are supplied
by the caller in bytes. Use `UINT64_MAX` for an unknown allocation. Checkpoint
disk bytes are reported separately and are not charged to RAM. An absent
requested device or sampled traversal produces an indeterminate verdict.

For unified memory, set `unified_memory` and provide the portion of the host
and device estimates that refers to the same allocation in `shared_bytes`.
The host budget then covers their union. For separate memory, budgets apply
independently. A zero budget is unlimited. A `fits` verdict describes the
declared estimate and does not guarantee peak RSS. Allocator overhead, driver
memory and any unreported application allocations are excluded unless the
caller includes them in the additional allocations.

The example CLI uses a synthetic river fixture and assumes zero additional
allocations unless supplied. It accepts repeated bet and raise fractions.

```sh
pe-river-preflight --model nlhe --combos 100 --bet 0.5 --bet 1
pe-river-preflight --model plo4 --host-bytes 1048576 --locked-bytes 4096
```

The exit code is 0 for fits, 2 for exceeds, 3 for indeterminate and 1 for invalid
arguments. The tests independently count two small trees, compare estimated
storage with storage counters and print process peak RSS separately. RSS is a
process high-water mark and includes unrelated allocations. A deliberately
underdeclared full-tree solve also verifies the runtime budget stop.

## Blocking integration follow-up

Studio does not yet invoke preflight. Before enabling large river solves in
Studio, wire the same resolved plan and betting configuration into this API,
display the report before allocation, and block execution for exceeds or
indeterminate verdicts until the user selects a supported configuration.
