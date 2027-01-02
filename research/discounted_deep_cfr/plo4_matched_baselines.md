# Matched tabular and neural PLO4 pilot

The [archived comparison](results/plo4-matched-baselines-v1/comparison.json)
uses the same weighted river fixture, initial pot of 2 units, bet of 1 unit,
and checkpoints 1/5/10/20 for OpenSpiel CFR+, OpenSpiel DCFR and two neural
variants. The tabular DCFR parameters are alpha 2, beta 0 and gamma 2.
Each checkpoint policy is exported and checked by the sequence-form LP and
OpenSpiel best response. The comparison checks policy hashes, recorded
certificate agreement, fixture identity and checkpoint schedules.

The [v2 comparison](results/plo4-matched-baselines-v2/comparison.json) uses
three neural seeds per variant. Tabular uses float64 and neural uses
float32, so precision is unmatched. The original v1 archive is retained.

| Solver | Final exploitability / pot | Source hits at 5% |
| --- | ---: | ---: |
| cfr-plus | 0.08078% | 1/1 |
| dcfr | 0.005911% | 1/1 |
| discounted-learned | 12.38% [9.046%, 14.13%] | 0/3 |
| predictive-learned | 13.02% [9.233%, 14.02%] | 0/3 |

This remains a tiny synthetic game. It does not cover the native #284
corpus or establish production readiness. The integration decision
remains NO-GO.
Tabular iterations and neural iterations have different work
units, so compare certified quality and measured time rather than iteration
counts alone.

V2 tabular solve time includes game setup, training and the current average-policy
construction. Neural solve time includes its average fit. The earlier neural
source-policy export is excluded from that historical solve metric. Elapsed time includes earlier checkpoint
evaluations and the current export and certification. Both exclude interpreter
startup and imports. Process peak RSS includes libraries and is sensitive to
the environment. Timings are exploratory and depend on machine load.

## Reproduce

Run from the repository root with the research dependencies installed.
Use new output directories for each run.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
F=research/sequence_form/fixtures/weighted_plo4_showdown_v1.json
mkdir /tmp/plo4-matched
for S in cfr-plus dcfr; do
  python -m research.discounted_deep_cfr.compare_tabular_plo4 \
    --fixture "$F" --output "/tmp/plo4-matched/$S" --solver "$S" \
    --targets 0.15 0.10 0.05 0.001 0.0005 0.0001
done
python -m research.discounted_deep_cfr.time_to_target_plo4 \
  --fixture "$F" --output /tmp/plo4-matched/neural --seeds 1 2 3 \
  --targets 0.15 0.10 0.05 0.001 0.0005 0.0001
python -m research.discounted_deep_cfr.compare_plo4_baselines \
  --run /tmp/plo4-matched/cfr-plus --run /tmp/plo4-matched/dcfr \
  --run /tmp/plo4-matched/neural/discounted-learned-1 \
  --run /tmp/plo4-matched/neural/discounted-learned-2 \
  --run /tmp/plo4-matched/neural/discounted-learned-3 \
  --run /tmp/plo4-matched/neural/predictive-learned-1 \
  --run /tmp/plo4-matched/neural/predictive-learned-2 \
  --run /tmp/plo4-matched/neural/predictive-learned-3 \
  --targets 0.15 0.10 0.05 0.001 0.0005 0.0001 \
  --output /tmp/plo4-matched/comparison.json
```

The archive contains all checkpoint policies for the listed runs. The tabular
loader bounds hand-pair expansion before evaluating showdowns.
The comparison validates recorded certificates and hashes. To recompute
certificates, load the fixture and pass each policy to the verifier described
in [the neural pilot](plo4_time_to_target.md).
