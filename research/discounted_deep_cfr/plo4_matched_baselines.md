# Matched tabular and neural PLO4 pilot

The [archived comparison](results/plo4-matched-baselines-v1/comparison.json)
uses the same weighted river fixture, initial pot of 2 units, bet of 1 unit,
and checkpoints 1/5/10/20 for OpenSpiel CFR+, OpenSpiel DCFR and two neural
variants. The tabular DCFR parameters are alpha 2, beta 0 and gamma 2.
Each checkpoint policy is exported and checked by the sequence-form LP and
OpenSpiel best response. The comparison checks policy hashes, recorded
certificate agreement, fixture identity and checkpoint schedules.

| Solver | Final exploitability / pot | First observed 5% target |
| --- | ---: | --- |
| CFR+ | 0.0808% | iteration 5 |
| DCFR | 0.00591% | iteration 5 |
| Deep DCFR+, learned baseline, seed 1 | 9.05% | censored |
| Deep PDCFR+, learned baseline, seed 1 | 9.23% | censored |

This is one seed on a tiny synthetic game. It supplies a tabular reference,
with no demonstrated neural speed advantage. It does not cover the native
#284 corpus or establish production readiness. The integration decision
remains NO-GO. Tabular iterations and neural iterations have different work
units, so compare certified quality and measured time rather than iteration
counts alone.

Solve time includes game setup and training. Neural solve time also includes
the current average-policy fit. Elapsed time includes earlier checkpoint
evaluations and the current export and certification. Both exclude interpreter
startup and imports. Process peak RSS includes libraries and is sensitive to
the environment. Timings are exploratory and depend on machine load.

## Reproduce

Run from the repository root with the research dependencies installed.
Use new output directories for each run.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
F=research/sequence_form/fixtures/weighted_plo4_showdown_v1.json
for S in cfr-plus dcfr; do
  python research/discounted_deep_cfr/compare_tabular_plo4.py \\
    --fixture "$F" --output "/tmp/plo4-$S" --solver "$S"
done
python research/discounted_deep_cfr/time_to_target_plo4.py \\
  --fixture "$F" --output /tmp/plo4-neural --seeds 1 \\
  --targets 0.15 0.10 0.05 0.001 0.0005 0.0001
python research/discounted_deep_cfr/compare_plo4_baselines.py \\
  --run /tmp/plo4-cfr-plus --run /tmp/plo4-dcfr \\
  --run /tmp/plo4-neural/discounted-learned-1 \\
  --run /tmp/plo4-neural/predictive-learned-1 \\
  --targets 0.15 0.10 0.05 0.001 0.0005 0.0001 \\
  --output /tmp/plo4-comparison.json
```

The archive contains all checkpoint policies for the four listed runs.
The comparison validates recorded certificates and hashes. To recompute
certificates, load the fixture and pass each policy to the verifier described
in [the neural pilot](plo4_time_to_target.md).
