# PLO4 wide weighted river campaign

This run addresses the 19,000-combo follow-up in #284. It compares CFR,
fixed DCFR and HS-DCFR(30) on three declared finite heads-up river games.
The [manifest and evidence](../../../benchmarks/solver/experiments/issue284_wide_weighted/)
contain the boards, stacks, pots, complete weighted ranges, legal joint
mass, tree and strategy hashes, exact independent BR certificates, native
checkpoint metrics, memory and timings. Each seat declares 19,000 combos,
including zero-weight rows. The generator excludes board cards. The certifier
reports live counts separately. Rake is zero, bets are half-pot and pot, raises use the
declared pot fraction and minimum raise, and the initial investment is zero.

Exploitability is half of NashConv for this two-player zero-sum game. Percent
of initial pot is 100 × exploitability in chips / initial pot in chips. The
certificate covers all legal deviations within the declared tree and ranges.
The inputs are synthetic and are not matched to a commercial solver.

## Results at 1,000 iterations

| Board | Method | Exploitability (% pot) | Solve process (s) | Independent BR process (s) |
|---|---|---:|---:|---:|
| K9 | CFR | 0.3798 | 594 | 8.6 |
| K9 | DCFR | 0.3090 | 527 | 7.6 |
| K9 | HS-DCFR(30) | 0.2222 | 265 | 3.2 |
| A7 | CFR | 0.3114 | 281 | 3.1 |
| A7 | DCFR | 0.2973 | 274 | 2.9 |
| A7 | HS-DCFR(30) | 0.2008 | 287 | 5.1 |
| QJ | CFR | 0.3617 | 314 | 9.3 |
| QJ | DCFR | 0.2853 | 401 | 3.6 |
| QJ | HS-DCFR(30) | 0.1875 | 313 | 3.1 |

All 36 checkpoints (100, 250, 500, 1,000) passed independent certification.
None reached 0.1%, 0.01% or 0.005% of pot. Time to those targets is censored
at the last measured checkpoint. The summary also reports the latest available
checkpoint at each solve-process wall budget without interpolation.
Peak lane RSS across the run was 96.5 MiB. Full per-point storage, terminal
counts, internal BR time and peak RSS are in the records.

The measurements used one worker on an Apple M5. Other processes were active
on the host, so wall times have uncontrolled contention and should not be
treated as isolated speedups. Each checkpoint starts a fresh process. Solve
process time includes internal BR, startup and export. Independent
certification is timed separately. The methods are deterministic on these
fixtures, with one shared range seed. The HS schedule uses horizon 1,000,
progress p = min(t / 1000, 1), alpha = 1 + 3p, beta = -1 - 2p and
gamma = 30 - 5p. Fixed DCFR uses (1.5, 0, 2).

## Reproduction

Build `pe-plo4-lane-a` and `pe-plo4-certify` from the revision in the
manifest. Binary SHA-256 values are recorded. Then run

```bash
python3 benchmarks/solver/plo4_wide_weighted.py \
  --lane /path/to/pe-plo4-lane-a --certify /path/to/pe-plo4-certify \
  --binary-revision a3f2d022c4f1c80b468f7f3171e666db8c33debb \
  --output /path/to/new-results
```

The runner retains complete inputs and certificate hashes. Frozen policies
are temporary and can be regenerated with the recorded binary and inputs.
Completed records are reused when resuming with the same manifest and binaries.
The historical smaller campaigns remain unchanged. No external solver
comparison or full-range certification is established by this run.
