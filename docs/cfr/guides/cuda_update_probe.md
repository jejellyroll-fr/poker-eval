# CUDA CFR update probe

The optional `pe-cuda-cfr-bench` tool compares the existing CUDA compute
adapter with the CPU reference on deterministic synthetic update batches.
It exercises CFR+ and DCFR with power-weighted averaging at three batch
sizes. It measures complete port calls, including host packing, transfers
and synchronization. It also compares final regrets, averages and policies.

```sh
cmake --build build --target pe-cuda-cfr-bench
build/tools/pe-cuda-cfr-bench --quick
build/tools/pe-cuda-cfr-bench --require-cuda > cuda-update-probe.json
```

The quick mode uses two sizes and three iterations. The full mode uses three
sizes and 20 iterations. Update time is the sum of all calls, including the
first call. Strategy time is one call after the updates. Without a CUDA
context, CUDA timings and parity are null. `--require-cuda` fails unless CUDA
parity is exercised for every requested batch size and regret mode. The CPU reference still runs on a CPU-only build.

With a CUDA context, the update probe now records CUDA stream events for
host-to-device copies, the update kernel and device-to-host copies. The
reported byte counts describe the requested allocations and copies, excluding
CUDA runtime overhead. Times are cumulative over updates and exclude host
packing. The strategy call is timed separately as a complete port call.
Profiling adds event overhead to the reported CUDA update wall time. Pageable
host memory and host submission delays can affect stream elapsed times.

The adapter applies effective update deltas prepared on the host and uses
float32 device storage. The CPU reference updates in float64. The support
check rejects modes outside vanilla, CFR+ and DCFR with regret matching and
the supported averaging modes.

The fixed-batch benchmark reports `residency_probe` when CUDA is available.
It runs the production update kernel in two modes on identical dense batches.
The per-call mode transfers the regret and average arrays on every update.
The resident mode uploads them once and reads them back after the last update.
Both modes upload slots and deltas for every update. The report includes
transfer bytes, CUDA event transfer and kernel times, peak requested device
bytes, and error against a float32 CPU reference. A measurement failure or
reference mismatch makes the benchmark fail.

Both modes allocate device buffers once to isolate transfer behavior. Event
timings include synchronization and may be affected by pageable host memory.
The production adapter still performs per-call transfers. The experiment
does not measure end-to-end solver speedup. On hosts without CUDA the probe
is null. The `residency_byte_model` remains available as a count cross-check.

## Matched PLO4 solves

On a CUDA host, run the matched fixed-iteration comparison with a new output
directory. It retains both raw reports and process timing output.

```sh
tools/bench_cuda_plo4.sh build/tools/pe-plo4-certify /tmp/plo4-cuda-run 64 20
```

The CUDA selection runs the runtime parity probe and refuses an unavailable
or unvalidated backend. The report includes process wall time, solver time,
post-solve exact best-response time, peak host RSS where available and the
difference in measured exploitability. Process time includes setup and the
runtime probe on the CUDA side. The system time utility has limited precision
for short runs. Run larger workloads and repeat measurements before drawing
performance conclusions.

This experiment covers generated PLO4 river ranges only. The post-solve
best response is not an independent certificate. Full corpus comparisons,
independent policy certification, convergence-target runs and measurements
on an NVIDIA host remain necessary before a production recommendation.
CPU defaults and existing capability gates remain unchanged.

## Repeated target checkpoints

The target runner compares fresh CPU and CUDA solves at the same iteration
budgets. Supply a target in milli-big-blinds per game and a new output file.

```sh
python3 tools/bench_cuda_plo4_targets.py \
  --binary build/tools/pe-plo4-certify --output /tmp/plo4-targets.json \
  --combos 64 --budgets 5 10 20 40 --repeats 3 --target-mbb 100 \
  --timeout-seconds 300
```

The report retains each solver response, process wall time, first observed
target checkpoint and the exploitability difference at matched budgets. A
target can be censored when no checkpoint reaches it. Failed backend calls
are recorded separately. The command exits unsuccessfully if any backend fails
or the difference exceeds `--parity-tolerance-mbb` (default 0.01). Adjust the
tolerance explicitly for the experiment. The process time includes the CUDA
parity probe and post-solve best response. Independent runs do not measure
continuous time to target. The runner uses generated PLO4 river ranges and the
solver's own best response, with the same limitations as the fixed-budget pilot.
Each solver process has a configurable wall-time limit of 300 seconds by
default. Timeouts, launch failures and invalid reports are retained as failed
measurements, so the remaining checkpoints can still run. A failed campaign
exits unsuccessfully.

## Frozen-policy certification

The lane also accepts `--update-backend cpu|cuda` for explicitly declared
river trees. CUDA selection requires a validated runtime capability and
fails if it is unavailable. The default remains CPU. The CUDA update adapter
uses float32 device storage as described above.

To compare matched solves and separately evaluate their exported average
policies, build both `pe-plo4-lane-a` and `pe-plo4-certify`, then run on the
same host with a new output directory.

```sh
python3 tools/bench_cuda_frozen_plo4.py \
  --lane build/tools/pe-plo4-lane-a --certifier build/tools/pe-plo4-certify \
  --range0 AsKsQd3c,AhAdKdKh --range1 9c8d5c6c,AcJdTd9d \
  --iterations 20 --repeats 3 --output /tmp/plo4-frozen-cuda
```

Each run saves the tree, frozen policy, solve report and certificate. An
independent Python oracle also evaluates the frozen policy and both best
responses using the research Omaha hand evaluator. It checks the policy
value and both gaps against the native certificate. Each best response
chooses one action per private hand and public decision, using the
opponent's reach probabilities and legal weighted deals.

The oracle supports the benchmark's pot-2, stack-4, single pot-sized bet
river tree without raises or rake. Supply a compact five-card board and
explicit ranges of at most 128 combos per seat. Unsupported inputs or a
disagreement fail the measurement. The oracle uses the declared tree
contract and verifies range hashes independently.

The summary compares maximum action-probability differences, per-player BR gaps
and exploitability, with configurable tolerances. It records solve and
separate certification process times, solve iterations per second and peak
host RSS when available. CUDA reports float32 update precision separately
from the configured storage precision. Its profile includes requested peak
device buffer bytes, transfer bytes and CUDA stream times for transfers and
kernel execution. Stream events add profiling overhead and exclude runtime
allocation overhead. CPU runs have a null CUDA profile.

Execution order alternates by repeat. Inputs supplied as `@PATH` are copied
into the campaign directory before execution. The summary records input
hashes and fails the campaign if native range hashes differ across runs or
if either binary changes or disappears. The summary is retained on these
integrity failures.
Failed or timed-out backends remain visible and cause an unsuccessful exit.
Use `--backends cpu` for a CPU-only smoke test. The native certifier shares
game and BR primitives with the solver. The Python oracle provides an
independent implementation for this bounded game. The example uses a bounded
single-size river tree and small explicit ranges. NVIDIA execution and speedup
must be established on a CUDA host.

## Certified time to target

The target runner uses the same frozen-policy certifier at each iteration
budget. It alternates backend order across budgets and repeats, retaining
the solve, policy, tree and certificate artifacts in a new output directory.

```sh
python3 tools/bench_cuda_frozen_targets.py \
  --lane build/tools/pe-plo4-lane-a --certifier build/tools/pe-plo4-certify \
  --range0 AsKsQd3c,AhAdKdKh --range1 9c8d5c6c,AcJdTd9d \
  --budgets 5 10 20 40 --repeats 3 --target-chips 0.1 \
  --output /tmp/plo4-certified-target
```

The first observed qualifying budget includes solve-process and native
certification-process wall time plus the Python oracle time. Each budget
starts a fresh solve. Earlier budgets and report processing are excluded. This is a checkpoint
estimate of time to target. A target that is never reached is censored.
Any failed measurement is recorded as failed, and prevents a speedup claim
for that repeat. Paired speedups require parity at every measured budget and
target hits for both backends. The headline median requires a valid pair in
every repeat. The conditional median and pair count remain available for
diagnosis when repeats fail or are censored. They can be biased toward runs
that reached the target and should not be used as the campaign speedup.
Invalid or nonpositive timings count as failures. A failed measurement or parity check makes the command
exit unsuccessfully. Use `--backends cpu` for a CPU-only smoke test.

The benchmark covers the declared single-size river tree. Establish CUDA
parity and performance on an NVIDIA host before drawing conclusions.
