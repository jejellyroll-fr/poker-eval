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
iterations. No solver stopping target was configured; each run used its full
100-iteration budget. Each solver-average policy and each fixed baseline was
evaluated with `pe-plo4-certify` against its exact declared tree and ordered
ranges. All six exact certificates measure best response and NashConv for
fixed policies on those finite contexts. They do not certify solver convergence
or an equilibrium. The raw `target_reached: false` flag records that no target
event was reported; it does not mean a configured target was attempted and
missed. Solver convergence is **INCONCLUSIVE**. The native certificate field `verdict:
certified` means the fixed-policy certificate passed its exactness checks; it
does not mean the DCFR run converged.

## Results

| Context | Board | Seed | Source policy NashConv | Always-check NashConv | Check minus source NashConv | Bet-half NashConv | Bet-half minus source NashConv |
|---|---|---:|---:|---:|---:|---:|---:|
| `plo4-prospective-heldout-a` | `Ac8s6d4h2c` | 3201 | 1.2876253361 | 13.3333333333 | +12.0457079973 | 31.3333333333 | +30.0457079973 |
| `plo4-prospective-heldout-b` | `Kd9s7h5d3c` | 3202 | 2.4388748033 | 25.0000000000 | +22.5611251967 | 62.5000000000 | +60.0611251967 |

The reported `13.3333`, `25`, `31.3333`, and `62.5` values are **NashConv in
chips**, not expected-value (EV) results. Deltas are differences in NashConv,
also in chips; they are not EV deltas. Exact per-seat best-response gaps and
exploitability values (chips and percent of reference pot) are in each
certificate. The verifier output does not include per-seat policy root EV, so
this report makes no root-EV claim. Larger NashConv means greater exploitability
for that fixed policy on its declared context; it is not a comparison of
equilibrium quality between converged solvers. Both source solver runs used
their full 100-iteration budget with no stopping target configured, so their
convergence status is INCONCLUSIVE. The per-profile tree hashes, ordered range
hashes, strategy hashes, exact certificates, policy files and SHA-256 values are in
`heldout-baseline-report-v1.json`.

## Classification and limitations

**VERIFIED:** two fresh solver contexts were generated from the frozen fixture;
their suit-canonical board keys, tree hashes and ordered range hashes are
distinct. The solver outputs and both predeclared constant baselines have exact
fixed-policy best-response/NashConv certificates. **Solver convergence is
INCONCLUSIVE** for both DCFR runs. No equilibrium verdict is made for those
outputs.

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
