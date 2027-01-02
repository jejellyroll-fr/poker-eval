# Native and neural PLO4 comparison

The [recorded pilot](results/native-neural-plo4-v1/summary.json) compares
native vanilla CFR with Deep PDCFR+ on the same weighted PLO4 river fixture.
The native bridge exports the average strategy in the declared range order.
The native certificate, independent sequence-form LP and OpenSpiel best
response must agree. The audit recomputes both independent evaluations for
all eight policies.

| Budget | Native exploitability / pot | Neural exploitability / pot |
| ---: | ---: | ---: |
| 1 | 16.964% | 12.395% |
| 5 | 6.964% | 8.971% |
| 10 | 3.387% | 9.046% |
| 20 | 1.693% | 9.233% |

At the 5% target, native first reaches the threshold at budget 10 and the
neural run is censored at 20. Neither reaches 0.1%. The table shows seed 1.
The [three-seed aggregate](results/native-neural-plo4-aggregate-v1.json)
records neural final exploitability from 9.233% to 14.023%, with all three
seeds censored at 5%. Native reaches 5% in all three repetitions.
The [discounted variant](results/native-discounted-plo4-aggregate-v1.json)
also misses 5% in all three seeds. Its final exploitability ranges from
9.046% to 14.131% of the pot, with a median of 12.377%.
This is a tiny synthetic game. It does not cover the #284 native spot corpus,
establish a population speedup, or change the production NO-GO decision.

Each budget starts a fresh process. Wall time includes interpreter imports,
game setup, solving, policy export and certification. Native certification
also runs inside the native executable. Neural solve and certification
times are recorded separately in its report. Native solve and internal
certification are combined in `native_process_seconds`. Worker and native
child peak RSS are separate high-water marks and must not be added as a
simultaneous peak. The native executable, CMake cache and project libraries
are hashed when a standard CMake build tree is available. System libraries
are not hashed. Different iteration counts represent different amounts of
work for the two algorithms.

The audit checks that resource measurements are finite and nonnegative,
that RSS values have declared units, and that measured phases fit within
the fresh process wall time. Use process wall time for end-to-end comparisons.
The partial solver and verification times have different boundaries on the
native and neural paths.

## Reproduce

Build the native bridge and install the optional research dependencies.
Run from the repository root with a fresh output directory.

```sh
cmake -S . -B /tmp/plo4-native-build -DCMAKE_BUILD_TYPE=Release -DBUILD_GPU=OFF
cmake --build /tmp/plo4-native-build --target pe-plo4-lock-solve --parallel
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
F=research/sequence_form/fixtures/weighted_plo4_showdown_v1.json
python research/discounted_deep_cfr/compare_native_neural_plo4.py \
  --fixture "$F" --binary /tmp/plo4-native-build/tools/pe-plo4-lock-solve \
  --output /tmp/plo4-native-neural --variant predictive --seed 1
python research/discounted_deep_cfr/audit_native_neural_plo4.py \
  --fixture "$F" --results /tmp/plo4-native-neural
PE_PLO4_LOCK_SOLVE=/tmp/plo4-native-build/tools/pe-plo4-lock-solve \
  python -m unittest research.discounted_deep_cfr.test_native_plo4_comparison
```

For repeated runs, use fresh directories with `--seed 2` and `--seed 3`,
then aggregate them with the first run.

```sh
python research/discounted_deep_cfr/aggregate_native_neural_plo4.py \
  --fixture "$F" --run /tmp/plo4-native-neural --run /tmp/plo4-seed2 \
  --run /tmp/plo4-seed3 --output /tmp/plo4-aggregate.json
```

The aggregator rechecks every policy and rejects mismatched builds, settings
and duplicate seeds. Repeat with other baselines and `--variant discounted`
for further comparisons. The archived results retain each policy and its
source report.
