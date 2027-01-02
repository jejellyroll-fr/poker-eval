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
The tree hash identifies the betting tree and model. The separate
`estimate_hash` identifies the versioned estimate inputs, including range
widths, declared big blind, resolved execution axes, budgets and declared additional allocations.
It changes when these inputs change, even if the betting tree stays the same.
It identifies the estimate, not the contents of the private ranges or a
complete solve configuration. An invalid or incomplete tree has no estimate
hash. Actions and combo-weighted
slots are exact for the constructed tree. `plan` contains the existing
rectangular storage and scratch estimate, which can differ from actual storage
capacity and process RSS. The preflight accounts for minimum storage capacity,
hash-map sizing and conservative adaptive promotion storage. The estimate is
not a certified upper bound. The additional
thread scratch, locked strategy, terminal and device allocations are supplied
by the caller in bytes. Use `UINT64_MAX` for an unknown allocation. Checkpoint
disk bytes are reported separately and are not charged to RAM. Set
`checkpoint_budget_bytes` to limit the declared checkpoint size. Zero means
unlimited. The v4 estimate identity includes this budget and the declared big blind.
An absent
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
pe-river-preflight --checkpoint-bytes 8192 --checkpoint-budget-bytes 4096
```

The CLI can also model asymmetric ranges, precision and a declared device
allocation. For example, this models an Apple unified-memory budget.

For the PLO4 lane A allocation model used by the Studio river fixture preview,
select `--lane-a 1` explicitly.

```sh
pe-river-preflight --model plo4 --lane-a 1 --combos 100 \
  --cached-blockers 1 --frozen-profile 0 --host-bytes 16777216
```

This mode derives lane scratch, blocker and optional frozen-profile allocations
from the bounded tree. Cached blockers default to enabled and the frozen
profile defaults to disabled. The report identifies the allocation model and
both settings. The generic extra-allocation, device-budget, unified-memory
and node-limit options are rejected in lane A mode because the lane API does
not accept them. The fixed tree limit still applies. The Studio preview uses
cached blockers with no frozen profile. Neither preview predicts the memory
of Studio's imported sampled solves.

```sh
pe-river-preflight --model nlhe --seat0-combos 100 --seat1-combos 80 \
  --precision f32 --device metal --device-available 1 --unified 1 \
  --host-bytes 17179869184 --thread-bytes 8589934592 \
  --device-extra-bytes 8589934592 --shared-bytes 8589934592
```

`--device-available` is a caller declaration. The command performs no GPU
probe or allocation. The `budgeted_host_bytes` field includes device
allocations when unified memory is selected, less the declared shared portion.
For separate memory, `--device-bytes` sets the device budget independently.
Allocation options accept `18446744073709551615` for an unknown allocation.
The checkpoint budget is a separate declared disk limit. The dry run does
not inspect free disk space or write a checkpoint.
Use `--traversal sampled` to obtain an indeterminate verdict for unknown
sampled-tree growth. Mixed precision likewise remains indeterminate.
The JSON records the requested axes and both range widths.

`count_basis.public_tree` describes the bounded public river tree.
`count_basis.infosets_and_slots` describes upper bounds computed from the
declared range widths, before blocker reachability is considered.
`estimated_memory_bytes` contains host, device and budgeted host estimates
when available, and is null when the estimate is unknown. The older numeric
component fields can be zero or partial on an indeterminate result. Consult
the verdict and estimate availability before using them. Checkpoint disk
bytes are reported separately and are null when declared unknown.

The exit code is 0 for fits, 2 for exceeds, 3 for indeterminate and 1 for invalid
arguments. The tests independently count two small trees, compare estimated
storage with storage counters and print process peak RSS separately. RSS is a
process high-water mark and includes unrelated allocations. A deliberately
underdeclared full-tree solve also verifies the runtime budget stop.

## PLO4 lane A

The versioned river tree in the lane A driver supports a dry run and an
optional budget gate using the same tree and range widths as the solve.
The estimate includes the cached blocker index when selected, the full-tree
update batch and a conservative allowance for traversal workspace. Passing
`--frozen-strategy PATH` also charges the resident profile. With
`--preflight-only`, the profile path is used only to declare that allocation.
The budget
also enables the solver's iteration-boundary memory guard.

```sh
pe-plo4-lane-a --bet-fractions 0.5 --raise-fractions none --combos 32 --preflight-only
pe-plo4-lane-a --bet-fractions 0.5 --raise-fractions none --combos 32 --preflight-host-bytes 100000000
```

Dry runs emit a JSON report. A refused solve exits before writing the tree
manifest or creating the solver. Estimates exclude unrelated process memory.

## Studio integration follow-up

Studio offers a bounded river fixture preview in Solver Setup. Select Hold'em
or PLO4, enter the combo count per seat, host budget in bytes and comma-separated
bet and raise fractions, then select **Preview river fixture**. The report uses
the selected precision and the fixture's pot of 20, stacks of 80 and blind
of 2. The PLO4 preview uses the same vector-lane scratch and cached-blocker
accounting as `pe-plo4-lane-a`, without a frozen profile. NLHE additional
allocations default to zero. A zero budget is unlimited.
The detailed report appears in the status view. Preview never starts a solve.

Studio currently launches the general sampled preflop solver. Its imported
trees do not match the bounded full-vector river model. A matching preflight
for that backend is still needed before Studio can display and enforce a
reliable estimate for those solves. The fixture preview must not be used as
a budget for an imported sampled solve.

Mixed precision remains unsupported by the storage backend and produces an indeterminate verdict.

## Inspect a sampled root

`pe-preflop-solve --preflight-only` loads the same ranges and optional tree
as a fresh solve, then reports the resolved root and game fingerprint before
creating the solver. For example

```sh
pe-preflop-solve --game holdem --range0 AsAh --range1 KcKd \
  --iterations 2 --samples 8 --raise 2.5 --max-ram 512 --preflight-only
```

The `preflight=` line contains a JSON object in bytes. A seeded, read-only
walk samples chance and visits all legal actions, stopping after four root
draws, 4,096 nodes or depth 128. It reports unique observed infosets and slots
and a two-array storage capacity estimate for that observed shape. The probe
does not evaluate terminal payoffs or update a strategy. `range_combos` is null
for a complete range sampled without materialization. Its estimates omit
scratch, adapter and process overhead, and do not predict future visits.

An imported tree also reports its declared node and action counts. Those
counts do not bound the private-hand and board-specific infosets created by
sampling. Peak host
memory, slots and checkpoint size are therefore unknown, and the command
returns 3 for an indeterminate result. It never writes the solve output or
loads a checkpoint. Resume requests are rejected. The adapter's recorded
bytes cover its description table only and are not a process memory estimate.
The runtime memory guard remains necessary. This inspection does not certify
an imported solve's memory use.

In Studio, select **Inspect current root** to run this inspection with the
selected tree, board, ranges and runtime budget. The status view shows the
CLI report. Inspection does not write a checkpoint or start training. An
indeterminate result leaves the runtime guard necessary for a subsequent solve.

## Tree construction and solve peaks

The report separates `tree_bytes`, `tree_build_peak_bytes` and
`solve_host_bytes`. The bounded tree builder grows its node array with
`realloc` for each node. The construction estimate allows the final old and
new arrays to coexist, totaling `(2 * nodes - 1) * sizeof(node)` bytes.
An in-place reallocation may use less memory. The host peak is the maximum
of the construction and solve phases. On unified memory, the budgeted peak is
the maximum of the construction peak and the solve host plus device payloads,
less their declared shared allocation. Device allocations are assumed to
start after tree construction. Allocator overhead, retained pages and process
RSS are excluded. The bounded dry run itself still constructs the public tree
before it can report a verdict, so `--max-nodes` limits that work.

Shared bytes cannot include the host-allocated public tree. A declaration
larger than the remaining host payload or the device payload yields an
indeterminate verdict.

## Isolated storage accounting probe

Build `test_river_preflight`, then run the probe against its executable.

```sh
cmake --build build/local --target test_river_preflight
python3 benchmarks/solver/river_memory_probe.py \
  --probe build/local/tests/test_river_preflight --output /tmp/river-memory.json
```

Each width and precision runs in a fresh process. The fixture materializes
regret and average arrays for four infosets. The report separates estimated
storage, staging and scratch from live storage accounting for the map,
metadata, values, staging and allocator overhead. The probe checks the
combined storage and staging allowance against live storage accounting.
It also reports the process peak RSS where the platform supports it.

RSS includes the executable, libraries, allocator and temporary preflight
allocations. It is not bounded by the solver allocation estimate. The probe
does not allocate traversal scratch or execute a solve, so it cannot validate
the scratch estimate or predict full-solver RSS. Use the runtime guard and
measure a representative solve separately before setting a production limit.

The isolated probe uses Linux `VmHWM` from `/proc/self/status` to exclude the
launcher’s pre-exec high-water mark. On macOS it uses `getrusage` in the
executed process. Missing RSS measurements fail the probe.
On Linux, add `--verify-linux-rss-isolation` to compare the child's peak
with and without a 96 MiB allocation in the launcher. This check is optional
because it deliberately increases the launcher's memory use.

## Measured bounded PLO4 river solves

The lane A preflight reports the peak decoded span allowance separately from
retained storage. The solve report exposes live staging and retained storage
counters. Compare the sum of estimated storage and peak spans with the live
storage counter, since the latter includes decoded staging. The estimate uses
a rectangular shape and can exceed the actual allocation.

Build the native driver in Release and run the isolated one-iteration probe.

```sh
cmake -S . -B /tmp/river-runtime-build -G Ninja -DBUILD_TESTS=OFF -DBUILD_BINDINGS=OFF
cmake --build /tmp/river-runtime-build --target pe-plo4-lane-a
python3 -m benchmarks.solver.river_runtime_memory \
  --binary /tmp/river-runtime-build/tools/pe-plo4-lane-a \
  --source-revision "$(git rev-parse HEAD)" --output /tmp/river-runtime-memory.json
```

The pinned macOS arm64 report is `benchmarks/solver/river_runtime_memory_macos_arm64.json`.
It covers two trees, three range widths and four precisions. Each solve runs
in a fresh process with one OpenMP thread. The report binds the binary and
lane source hashes. Its source revision identifies the base before the
reporting changes in this patch.

The probe checks exact host-budget boundaries and verifies a solve with an insufficient
budget refuses before writing artifacts. It records process peak RSS and the
signed difference from the host estimate separately. RSS includes libraries,
allocator behavior and other process memory. These measurements do not
establish an RSS bound or validate GPU and sampled traversals. The native
runtime guard for an underestimated tree is exercised by
`test_river_preflight`.
