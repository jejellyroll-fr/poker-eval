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
