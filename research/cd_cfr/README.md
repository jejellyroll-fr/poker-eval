# Kuhn scheduling experiment

The bounded experiment calls the native #356 scheduler from a tabular Kuhn
solver. Each round traverses all six deals, computes exact local
counterfactual regrets for the current dyadic policy and averages using own
reach. Uniform CFR updates all 12 information sets. The scheduled variant
updates the first four returned by the native scheduler, using the largest
local regret as a heuristic improvement estimate and unit cost. The stale
variant first submits the preceding round's evidence, then refreshes it when
requested. Every policy change invalidates that evidence.

An independent exhaustive pure-response traversal computes exact NashConv
for the frozen average policy every ten rounds. The native best-snapshot
tracker selects a certificate and the experiment retains the matching
policy. A cooperative time limit is available with `--seconds`. A final
certificate is computed at the stopping boundary and can exceed that limit.

```sh
cmake -S . -B /tmp/poker-build -DCMAKE_BUILD_TYPE=Release
cmake --build /tmp/poker-build --target poker_solver
python3 -m research.cd_cfr.kuhn_campaign \
  --library /path/to/libpoker_solver.dylib \
  --rounds 200 --batch 4 --repeats 3 --output /tmp/kuhn-campaign.json
```

Use the platform's shared-library suffix. The report records the library
hash, environment, process peak RSS, timing components, full checkpoints,
targets, update counts, recertifications and best frozen policies.

## Measured result

The checked-in report covers three repetitions on one host. At 200 rounds,
best NashConv was approximately 0.03461 for uniform CFR and 0.02175 for the
scheduled variant. The first 0.05 checkpoint occurred at rounds 110 and 70
respectively. Neither reached 0.02. The stale variant recovered the same
policy after additional recertification requests.

This is a small-game heuristic experiment. All variants perform a full
traversal each round, including local regret computation. The scheduler
reduces the number of regret updates, not the traversal cost. Wall times are
short and include exhaustive certification. The experiment establishes no
general convergence or PLO speed guarantee. A production decision still
requires real traversal savings, additional ablations and independent
original-game measurements.
