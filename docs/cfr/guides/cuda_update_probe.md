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
context, CUDA timings and parity are null. `--require-cuda` fails if CUDA
cannot be exercised. The CPU reference still runs on a CPU-only build.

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

The fixed-batch benchmark includes a `residency_byte_model` for each case.
It assumes the regret and average arrays are uploaded once, deltas and slot
indices are uploaded on every update, and the arrays are read back once after
the final update. The current adapter copies the full arrays each time.
The model excludes host coherence, allocation and synchronization costs.
It provides transfer counts only. Resident execution and its speedup have not
been measured or implemented by this benchmark.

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
