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

The transfer estimate follows the current adapter's per-call copies for this
fully populated, unique-slot workload. The device allocation estimate covers
the update arrays and excludes runtime overhead. Neither is a measured
high-water mark. Kernel and transfer event times are currently unavailable.
The adapter applies effective update deltas prepared on the host and uses
float32 device storage. The CPU reference updates in float64. The support
check rejects modes outside vanilla, CFR+ and DCFR with regret matching and
the supported averaging modes.

This is a numerical port probe. It does not measure full solver convergence,
prove a speedup on a real poker workload or open the runtime parity gate.
Before a recommendation, run on a CUDA host, collect device event timing and
memory telemetry, and compare complete solves and independent certificates
under matched workloads. The existing CPU default and capability gates remain
unchanged.
