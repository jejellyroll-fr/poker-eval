# River preflight accounting

The bounded preflight reports a rectangular solver storage estimate and
additional declared allocations. A fits verdict uses the supplied budgets
and known inputs. Process RSS includes the executable, libraries, allocator
behavior and other allocations outside the solver accounting.

The dry-run JSON reports exact bounded-tree counts and the rectangular slot
count separately. The rectangular count drives allocation estimates and can
exceed the exact slots for asymmetric ranges. `span_peak_bytes` is the peak
decoded span allowance and `span_retained_bytes` is the estimated span
retained at an iteration boundary. The host estimate includes the retained
tree node array, peak span allowance, scratch and declared host allocations.
`tree_bytes` is the requested node-array allocation, excluding allocator
overhead and temporary tree-building allocations. Checkpoint disk bytes have
their own budget. Process RSS, undeclared allocations, device driver overhead
and filesystem overhead are outside this estimate.

The runtime RAM guard checks held storage and the game adapter's reported
footprint at iteration boundaries for full-vector solves and at heartbeat
checks for sampled solves. Sampled checks also reserve the largest observed
growth between checks. An overflowing footprint saturates at UINT64_MAX and
stops a budgeted solve. The look-ahead comparison uses the remaining budget
to avoid unsigned addition overflow. These checks do not enforce an RSS cap
or prevent allocations within an iteration.

Tree and weighted-range fingerprints are computed incrementally from the
existing canonical text format. Hashing does not retain a text copy of the
tree or range. The bounded tree itself still needs memory during inspection,
and the node limit controls its size.

Device availability is a caller declaration. A declared device allocation
requires an available device even when the execution plan uses CPU stages.
For a terminal-only GPU stage, supply a nonzero device allocation allowance
because the plan does not estimate terminal device buffers. An unknown
allowance leaves the verdict indeterminate.

The [attribution run](../../../benchmarks/solver/river_runtime_memory_attribution_macos_arm64.json)
compares two synthetic PLO4 river trees at 32, 128 and 256 combos per seat
and four precisions. The independent tree counts are 9 nodes, 4 decisions and
8 actions for half-pot without raises, and 27 nodes, 10 decisions and 26 actions
for half-pot and pot with a half-pot raise. Slots equal actions times the
common seat width in these fixtures.

Estimated components sum to the preflight host estimate. Live storage reports
retained strategy, staging, allocator overhead and the remaining storage
object bytes. Metadata is included in retained strategy. The storage allowance
includes the estimated peak staging span. RSS minus the host estimate is
reported separately and may be positive. The estimate is not an RSS bound.
The test also checks the exact budget boundary and refusal before solving.

Reproduce with a built `pe-plo4-lane-a` and a new output path

```bash
python3 benchmarks/solver/river_runtime_memory.py \
  --binary /path/to/pe-plo4-lane-a --source-revision <binary-commit> \
  --output /path/to/new-report.json
```

The report records the binary hash and source revision. The older v1
measurements remain available for historical comparison.
