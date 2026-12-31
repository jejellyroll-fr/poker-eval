# First-order reference validation

LCFR uses the existing native `PE_PRESET_LCFR`. Its CPU reference applies
iteration weight t to both signed regret increments and average-strategy
increments. The preset selects `PE_REGRET_LINEAR` and `PE_AVG_LINEAR`.
Linear averaging alone is insufficient to identify LCFR. The native
`test_compute_cpu_ref` checks two successive weighted updates, including
a negative cumulative regret. See [Brown and Sandholm](https://arxiv.org/abs/1809.04040).

Mirror Prox and EGT use separate F64 realization-plan updates over the
existing sequence-form flow constraints. Both use Euclidean projections
implemented with SLSQP. The measured LP saddle gap and best-response
exploitability are the numerical checks. The EGT theoretical bound assumes
exact projections and is not a certificate for the numerical implementation.
The supported scope is finite two-player sequential zero-sum games with
perfect recall. Zero-reach behavior conversion follows the existing oracle's
uniform legal-action convention.

Mirror Prox uses step size 0.5 divided by the payoff matrix Frobenius norm.
EGT alternates smoothing updates with tau = 2/(k+3), starting at k = 0.
Both run a fixed iteration count without a gap-based stopping rule. State and
projections use float64. SLSQP uses the requested projection tolerance
(default 1e-10), and the projection feasibility check uses 1e-7.

## Checkpoints

The `--checkpoint` option writes state atomically after the requested
iterations. `--resume` loads a compatible checkpoint and performs the
requested number of additional iterations. The identity covers the game
string, payoff matrix, flow constraints, projection tolerance and algorithm
version. State validation checks feasibility and the EGT smoothing schedule.
Changing the game or projection tolerance requires a new run.

```bash
python3 research/sequence_form/mirror_prox.py --game kuhn_poker \
  --iterations 5 --checkpoint /tmp/mp-state.json --output /tmp/mp5.json
python3 research/sequence_form/mirror_prox.py --game kuhn_poker \
  --iterations 5 --resume /tmp/mp-state.json --output /tmp/mp10.json
python3 -m unittest research.sequence_form.test_first_order_state
```

The same options work for `egt.py`. The unit tests check hand-calculated
one-step updates, zero payoffs, incompatible checkpoints and exact agreement
between split and uninterrupted runs. The Kuhn fixture also checks the LP
value, zero-reach conversion, feasible plans and agreement between LP and
best-response gaps. The optional OpenSpiel and SciPy
dependencies are required. The repository's Docker environment pins
OpenSpiel 1.2. The local measurements below used OpenSpiel 2.0.2, Python 3.11.15,
NumPy 2.4.6 and SciPy 1.17.1 on Apple Silicon macOS. They are diagnostic
single runs with BLAS and OpenMP thread counts set to one.

## Reproduction and measurements

Run either script with `--game kuhn_poker` or `--game leduc_poker`,
`--iterations` and an explicit `--output` path. Reports contain LP values,
flow residuals, measured BR, solve and BR times, process peak RSS and
algorithm matrix-vector product counts. Peak RSS includes the full process.
The native LCFR update test is run with

```bash
ctest --test-dir <build-directory> --output-on-failure -R '^test_compute_cpu_ref$'
```

These reference runs use the original game quality scale. The Leduc
two-iteration runs are smoke checks, and have substantial remaining gap.
Projection cost makes these dense reference implementations unsuitable
for large games. Timings are diagnostic and carry no speedup guarantee.

| Game | Method | Iterations | Saddle gap | BR exploitability | Solve seconds | BR seconds | Peak RSS bytes |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Kuhn | Mirror Prox | 300 | 0.01837 | 0.00918 | 0.924 | 0.0037 | 88276992 |
| Kuhn | EGT | 50 | 0.01449 | 0.00724 | 0.056 | 0.0023 | 87687168 |
| Leduc | Mirror Prox | 2 | 4.56797 | 2.28399 | 35.898 | 0.884 | 182468608 |
| Leduc | EGT | 2 | 3.45812 | 1.72906 | 29.360 | 0.409 | 255410176 |

The Kuhn runs meet a NashConv target of 0.02. The native LCFR policy is
exported and independently evaluated by OpenSpiel. Its NashConv is
0.016705 at 1,000 iterations. A comparison harness verifies agreement with
the native BR evaluator and measures process wall time for all three methods.

| Kuhn method | Iterations | BR NashConv | Process wall seconds | Peak RSS bytes | Matrix products | BR seconds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Native LCFR | 1000 | 0.016705 | 1.715 | 2883584 | not measured | 0.00055 |
| Mirror Prox | 300 | 0.018366 | 1.536 | 88915968 | 1200 | 0.00202 |
| EGT | 50 | 0.014489 | 0.889 | 87670784 | 152 | 0.00491 |

These are single observations at fixed iteration counts, including process
startup and reporting. They do not establish a time-to-target distribution
or a general speedup. Native LCFR on Leduc is outside this harness.
The Python methods cross-check LP saddle gap against BR NashConv to 1e-8.
Their BR timing includes the LP gap measurement. Native peak RSS is measured
for the child process where supported. Matrix products count algorithm work
and exclude reporting.

```bash
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python3 research/sequence_form/mirror_prox.py --game kuhn_poker \
  --iterations 300 --output /tmp/mp-kuhn.json
python3 research/sequence_form/egt.py --game kuhn_poker \
  --iterations 50 --output /tmp/egt-kuhn.json
python3 research/sequence_form/mirror_prox.py --game leduc_poker \
  --iterations 2 --output /tmp/mp-leduc.json
python3 research/sequence_form/egt.py --game leduc_poker \
  --iterations 2 --output /tmp/egt-leduc.json
```

To reproduce the matched Kuhn comparison after building the
`test_lcfr_kuhn_reference` target

```bash
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
  python3 research/sequence_form/compare_kuhn_first_order.py \
  --lcfr-binary <build-directory>/tests/test_lcfr_kuhn_reference \
  --output-dir /tmp/kuhn-first-order
```

The output directory contains the raw native policy, both first-order
reports and the comparison summary.
