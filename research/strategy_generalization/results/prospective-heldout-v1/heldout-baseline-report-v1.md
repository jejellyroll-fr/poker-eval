# Prospective fresh-context PLO4 report

## Protocol and evidence scope

The protocol in `heldout-prospective-protocol-v1.json` was frozen before the
successful solver runs or baseline evaluation. Its two board specifications
were checked against historical fixture boards under all suit permutations;
the first proposal was rejected by that check and replaced before the freeze.
The final board keys and exact weighted ranges are distinct from the existing
fixtures. The frozen candidate generators are always-check and bet-half-pot
when legal, with zero tuning. No candidate or prior was selected from held-out
outcomes.

The bounded `pe-plo4-lane-a` DCFR runs used seeds 3201 and 3202 at 100
iterations. Each solver-average policy and each fixed baseline was evaluated
with `pe-plo4-certify` against its exact declared tree and ordered ranges.
All six certificates are exact for those finite contexts. Solver target
convergence was not reached by 100 iterations; exact certification still
returns best-response/NashConv values for each frozen policy.

## Results

| Context | Board | Seed | Target solver NashConv | Always-check NashConv | Check delta | Bet-half NashConv | Bet-half delta |
|---|---|---:|---:|---:|---:|---:|---:|
| `plo4-prospective-heldout-a` | `Ac8s6d4h2c` | 3201 | 1.2876253361 | 13.3333333333 | +12.0457079973 | 31.3333333333 | +30.0457079973 |
| `plo4-prospective-heldout-b` | `Kd9s7h5d3c` | 3202 | 2.4388748033 | 25.0000000000 | +22.5611251967 | 62.5000000000 | +60.0611251967 |

All values are chips. Positive deltas mean the fixed baseline has higher
NashConv (worse equilibrium quality) than that context's fresh target solver.
The source solver reached its 100-iteration budget but not its internal target
on both contexts. The per-profile tree hashes, ordered range hashes, strategy
hashes, exact certificates, policy files and SHA-256 values are in
`heldout-baseline-report-v1.json`.

## Classification and limitations

**VERIFIED:** two fresh solver contexts were generated from the frozen fixture;
their suit-canonical board keys, tree hashes and ordered range hashes are
distinct. The solver outputs and both predeclared constant baselines have exact
per-context certificates.

**UNSUPPORTED:** this is not a held-out score for a trained or transferred
candidate. Historical solver checkpoint ancestry is not persisted, and no
candidate was trained on a disjoint lineage then transferred into these fresh
contexts. Constant action baselines are controls, not learned generalization.
No population claim, uncertainty interval, PLO5/6 claim, or robust model-mixture
claim follows from two synthetic river fixtures.

The repository's generic profile adapter also emits a per-combo argmax policy
when run. That post-hoc diagnostic is excluded from this report and from the
frozen candidate set.

The protocol manifest SHA-256 is
`b7fb4e768a1d9b4b4ada61cbf6692e3305850ceefc486e2ed5bb67b97fe6a2ac`. The
native lane and certifier binary hashes, exact tree/range hashes, policy
artifact hashes and per-certificate SHA-256 values are persisted in the JSON
report. Each solver output records an empty parent-checkpoint list: it was
generated from the frozen fixture and seed, not resumed from a historical
checkpoint. This does not establish a training-candidate lineage.

## Reproduction

```sh
rtk cmake --preset release -B build-heldout
rtk cmake --build build-heldout --target pe-plo4-lane-a pe-plo4-certify -j 8
rtk python3 research/strategy_generalization/run_frozen_heldout_baselines.py
rtk pytest -q tests/test_prospective_heldout_protocol.py tests/test_heldout_generalization_manifest.py
```
