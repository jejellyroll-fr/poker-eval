# Original-game quality and resource costs

The [resource campaign](quality_resources_results.json) runs the existing
matched river experiment in a fresh process for each PLO4/5/6 policy and
repeats it three times. All modes share an original-game fingerprint covering
the board, hands, weights, ranks, evaluator and payoff. The abstraction
mapping is excluded from that fingerprint. A mismatched game is rejected.

The report includes original and internal NashConv, policy value, deviation
gains, preprocessing, solve and checkpoint evaluation times, and full-worker
peak RSS. RSS includes Python and NumPy and is unavailable on unsupported
platforms. It is not a per-target memory estimate. Phase time to an observed
target sums preprocessing, solve and all checkpoint evaluations through that
checkpoint. Full process wall time also includes startup and serialization.
Each target is the first observed checkpoint, with no interpolation.
Phase comparisons require every declared abstraction mode and target for each
repeat and card count. Duplicate runs or targets, missing references, invalid
observed timings and differing original-game fingerprints are rejected.
The v2 campaign also checks the full requested card/repeat/mode grid.
First target crossings and phase costs are reconstructed from the measured
checkpoints before comparison. Missing whole groups or altered crossing
claims fail validation. Historical v1 reports remain unchanged.

The lossy modes did not reach the declared original-game targets in these
fixtures. Their matched speedups are therefore unavailable. The results
apply to the finite synthetic single-bet river games. They do not establish
full-range or multi-street quality, and host contention may affect timings.

The recorded source hashes refer to the campaign source at revision
`d3e4d53624b4aefa214b63d38d9cc98bd3a62d3d`. Subsequent changes annotate
local subprocess calls for static analysis without changing execution.

Reproduce from the repository root with NumPy installed and a new output path

```bash
python3 -m research.abstraction_eval.quality_resources --output /path/to/new.json
OPENBLAS_NUM_THREADS=1 python3 -m unittest research.abstraction_eval.test_quality_resources
```
