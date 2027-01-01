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

## Scheduling ablations

The ablation runner varies certification frequency, minimum visits, maximum
wait, priority estimates and evidence freshness. The inverted priority
deliberately favors low estimated gains. Each frozen policy is checked with
the independent exhaustive response oracle. Target summaries retain censored
runs and omit a median hit time unless every repetition reached the target.

```sh
python3 -m research.cd_cfr.kuhn_ablations \
  --library /path/to/libpoker_solver.dylib \
  --rounds 80 --repeats 3 --output /tmp/kuhn-ablations.json
```

The checked-in `results/kuhn_ablations.json` records three repetitions and
the source and library hashes. The median best NashConv and total wall time
on that host were approximately as follows.

| Variant | NashConv | Seconds |
| --- | ---: | ---: |
| Uniform | 0.05747 | 0.160 |
| Scheduled | 0.04664 | 0.165 |
| Certify every round | 0.04200 | 1.387 |
| Certify every 50 rounds | 0.04664 | 0.100 |
| Relaxed wait | 0.04707 | 0.174 |
| Three minimum visits | 0.04485 | 0.215 |
| Flat priority | 0.26745 | 0.157 |
| Inverted priority | 0.51823 | 0.144 |
| Stale evidence with refresh | 0.04664 | 0.186 |

Certification frequency changes which snapshots can be selected as best.
Times include full traversal and certification and are short, so these
measurements do not establish the proposed PLO speed gate. Peak RSS is for
the entire process, not an isolated per-variant measurement. No convergence
guarantee is asserted for selective updates.

## PLO4 scheduling ablations

`plo_ablations` runs uniform and selective updates on the five bounded river
spots. It varies cost, priority, minimum visits, maximum wait, evidence
freshness and certification frequency one at a time. Each run uses a separate
process, records peak RSS, and replays its best frozen policy with the rational
response oracle. Stale evidence is rejected by the scheduler and the universal
payoff bound is reissued for the current snapshot before solving.

```sh
cc -std=c11 -O2 -dynamiclib -I include src/solver/domain/cd_cfr_scheduler.c \
  -o /tmp/libcd_cfr_scheduler.dylib
python3 -m research.cd_cfr.plo_ablations \
  --library /tmp/libcd_cfr_scheduler.dylib --rounds 80 --hands 8 \
  --batch 8 --interval 20 --repeats 3 --output /tmp/plo-ablations.json.gz
```

On Linux use `-shared -fPIC` and a `.so` output. An optional `--seconds`
limit stops cooperatively after an iteration and still certifies the final
snapshot. `--spot` can be repeated to restrict the suite. Outputs must be new.
Target times include fixture setup and certification, and exclude interpreter
startup. Process wall time is recorded separately. A speed gate requires all
paired runs to reach the target and a median speedup of at least 1.25.
Unreached targets remain censored. Small bounded fixtures and short timings do
not establish a production PLO speedup or a convergence guarantee.

The recorded `results/plo_ablations_macos_arm64.json.gz` covers 80 rounds,
8 hands per seat and three repetitions on all five spots. The selective
baseline passed none of the 15 spot/target speed gates. Sparse certification
passed one gate on `a7_dry` at 5% of pot. These short measurements are
exploratory. The report retains individual runs, censored targets, process RSS,
and policies for independent replay.
