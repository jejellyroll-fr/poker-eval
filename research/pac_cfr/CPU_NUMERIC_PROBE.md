# CPU numerical probe

The [recorded probe](cpu_numeric_budget_macos_arm64.json) compiles the existing
CPU SIMD implementation and exercises every available explicit kernel for
F64 dot, F32 positive sum and F32 regret normalization. It includes scalar
and vector tails, cancellation, thin mass, ties and zero positive mass.
Unavailable ISAs are absent from the result.

The standalone build disables fast math and implicit contraction. Explicit
FMA instructions in the kernel remain possible. The probe checks round to
nearest, gradual underflow and the C evaluation method before evaluating
bounds. Unsupported arithmetic modes are unverified. The binary and source
hashes identify the tested build.

For these finite reductions the envelope uses an operation bound
K = 4N + 64, larger than the scalar or lane reductions in this implementation.
With unit roundoff u and half the smallest subnormal eta, the absolute
envelope is (K u sum(abs(terms)) + K eta) / (1 - K u).
Inputs to the F32 sum are first converted to F32. Normalization uses the
positive-sum interval and a rounded division. A denominator whose lower
bound is nonpositive cannot establish a normalization bound.

The report distinguishes observed error from whether the entire conservative
interval fits the declared tolerance. A bound can fail while the observed
value passes. Zero positive mass is refused by the kernel and says nothing
about structural legality. No solver convergence, GPU arithmetic or other
compiler configuration is certified by this probe.

Reproduce on a POSIX host with a C compiler and a new output path

```bash
python3 -m research.pac_cfr.cpu_numeric_budget --output /path/to/new.json
python3 -m unittest research.pac_cfr.test_cpu_numeric_budget
```
# Probe input validation

The evaluator rejects unequal or empty input vectors, nonfinite values,
unrepresentable binary32 regret inputs, malformed policy lengths, and negative
or nonfinite policy entries. An exactly zero positive support must yield zero
mass even when the conservative reduction interval includes tiny positive
numbers. Thin positive mass remains unverified when its interval includes zero.
Invalid observations raise an error and must be excluded from comparisons.

# Regret and average updates

The v2 probe also runs the production uniform and discounted update kernels
with clipping both enabled and disabled. The discounted fixture uses separate
positive and negative factors of 0.75 and 0.5 and an average scale of 0.25.
Clipping is applied to the updated regret. The independent evaluator checks
each regret and average against rational reference values and conservative
binary64 rounding intervals. Both observed and interval budget results are
reported with absolute and relative tolerances of 1e-12.

The [arm64 v2 report](cpu_numeric_updates_macos_arm64.json) includes a
clipping boundary fixture, scalar and NEON results, and source hashes.
The standalone build disables implicit contraction. These measurements cover
the declared inputs and compiler flags only. They do not establish GPU
accuracy or a solver convergence guarantee. Historical v1 results remain
unchanged.

## Timing eligibility

The optional native timing runs in the same process, with the same input
vectors and arithmetic mode as the numerical probe. Each iteration performs
dot, positive sum, regret matching and all four update modes. It includes
input copies, a volatile result accumulator and loop overhead. After 32 warmup
iterations the probe measures elapsed monotonic time. The result is a kernel
microbenchmark, not solver wall time or time to certified quality.

`cpu_ranking_gate.rank` requires matching binary identity, exact binary64
input hashes, workload, iteration count and timing from the native report.
Reports are keyed by precision path. An escalated path needs its own report.
Historical reports without timing evidence cannot be ranked. If eligible
measurements for a case have different iteration counts, none are ranked.
The report is local evidence and is not tamper-proof.

Each native report contains one timing per case, precision path and kernel.
The ranking rejects all copies of a duplicated timing for that combination.
Repeated measurements require distinct probe reports and a separate aggregation
procedure before they can be compared as independent trials.

The gate excludes failures of either the observed or conservative budget for
dot, positive sum, normalization and all update modes. Thin mass without a
verified normalization is excluded. Exact zero support is accepted as a
refusal of normalization, with no policy to rank. Rankings are grouped by
case and rejected measurements retain their reasons. The gate does not
certify policy EV, exploitability or solver convergence.

New v3 reports retain the native hexadecimal observations, including update
outputs and timings. The ranking gate recomputes numerical results from those
observations and rejects discrepancies. Audit all cases without a compiler
with the following command

```bash
python3 -m research.pac_cfr.cpu_numeric_budget --audit /path/to/new.json
```

Historical v2 reports lack raw observations. Ranking rejects them by default.
Use `--allow-legacy` with `cpu_ranking_gate` to inspect their recorded verdicts.
Replay checks internal consistency and does not authenticate the native run.
V3 replay also requires the declared precision path, budgets, compiler flags,
and timing workload to match the probe contract. Binary, probe, kernel and
evaluator digests must be present in SHA-256 form. These digests identify
declared artifacts and do not provide a signature or build attestation.

```bash
python3 -m research.pac_cfr.cpu_numeric_budget --iterations 20000 --output /path/to/new.json
python3 -m research.pac_cfr.cpu_ranking_gate /path/to/new.json
python3 -m unittest research.pac_cfr.test_cpu_numeric_budget research.pac_cfr.test_cpu_ranking_gate
```

The [recorded timed run](cpu_numeric_timed_macos_arm64.json) includes the raw
numerical evidence and timings. On that run scalar and NEON were eligible for
positive, zero-positive, near-tie and update-boundary inputs. Cancellation,
mixed-tail and thin-mass inputs failed the dot, positive-sum and normalization
budgets respectively. A single timing run does not establish a speedup.

## Value after normalization

The v3 ranking gate also checks the value of the observed normalized policy
against the probe's second input vector, interpreted as fixed action values.
The reference uses the positive binary32 regret inputs. Both projections use
exact rational arithmetic. The interval propagates the normalization bound
through the signed action values. It excludes errors in the action values and
does not certify solver EV or exploitability. A zero-support action must have
zero policy mass. Input support lost in binary32 conversion and denominators
without a positive lower bound remain unverified.

```bash
python3 -m research.pac_cfr.policy_value_budget /path/to/new.json
python3 -m unittest research.pac_cfr.test_policy_value_budget
```

The command replays the v3 report before calculating projections. Zero-mass
cases have no policy value. Observed and conservative budget decisions are
reported separately. Historical reports are unchanged.
