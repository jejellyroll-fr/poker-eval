# Issue #284 — weighted PLO4 river, multiple bet sizes

This follow-up measures three finite HU river games at 32 declared
combinations per seat. Each board has three seeded asymmetric weighted
ranges, including zero weights and shared hands. The archive contains the
complete ranges, tree manifests, frozen average strategies, lane reports and
independent #632 certificates for all 108 checkpoints.

The K9, A7 and QJ boards use the pot and stack values in the campaign script.
The tree permits half-pot and pot bets, pot raises, a minimum raise of two
chips and short all-ins. There is no rake or additional dead card. Both seats
start with zero prior investment. Legal deals are weighted by the product of
the two combo weights and conditioned on card compatibility. The independent
certifier checks the tree, ranges, strategy identity and joint mass.

Each checkpoint is a fresh solve from zero at 100, 250, 500 or 1,000
iterations. HS-DCFR(30) uses a fixed horizon of 1,000. Matched-wall budgets
select the latest checkpoint whose solve process fits the budget. This time
includes internal BR and artifact export. Independent certification time is
reported separately. The summary records native solve and BR seconds,
process times, peak RSS, range sizes and legal joint mass per checkpoint.
Unavailable checkpoints and unreached targets remain explicit. Times are
host-specific. The summary records the host, source revision and binary hashes.

## Results

All 108 frozen profiles were independently certified. No run reached 0.1%,
0.01% or 0.005% of the initial pot by 1,000 iterations. The table gives
median certified exploitability in percent of the initial pot, followed by
the minimum and maximum across the three seeded range samples.

| Board | CFR | DCFR | HS-DCFR(30) |
| --- | ---: | ---: | ---: |
| K9 | 3.788 [2.902, 5.878] | 3.231 [2.658, 5.704] | 3.321 [2.616, 5.865] |
| A7 | 5.344 [4.797, 5.390] | 5.360 [5.263, 5.531] | 5.370 [5.316, 5.573] |
| QJ | 3.618 [2.261, 3.708] | 3.056 [2.668, 3.696] | 3.129 [2.758, 3.786] |

Per-seed quality values and checkpoint costs are in `summary.json`.
The results certify each declared finite game only. They do not establish
full-range quality or equivalence to an external solver.

## Reproduce

```sh
cmake -S . -B /tmp/poker-build-284-weighted -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTS=OFF -DBUILD_EXAMPLES=OFF
cmake --build /tmp/poker-build-284-weighted --target pe-plo4-lane-a pe-plo4-certify
python3 benchmarks/solver/plo4_weighted_river_campaign.py \
  --lane /tmp/poker-build-284-weighted/tools/pe-plo4-lane-a \
  --certify /tmp/poker-build-284-weighted/tools/pe-plo4-certify \
  --output /tmp/issue284-weighted
```

The default width is 32. Larger widths can be requested with `--width`
subject to the native solver and certifier resource limits. The published
campaign is a small weighted-tree study, and the 19,000-combo simple-tree
measurements remain a separate experiment.

## Audit of target hits

`issue284_weighted_multisize/target_audit_v1.json` records the first observed
checkpoint for each seed and target, later regressions and censored runs.
The all-seed median is omitted if any seed is censored. The separate hit-only
median describes successful runs only and cannot rank complete campaigns.
Checkpoint runs start from zero, so their times do not establish a continuous
first-crossing time. The audit checks the complete matched grid and declared
certificate identities; it does not rerun the independent certifier.

```sh
python3 -m benchmarks.solver.plo4_weighted_target_audit \
  benchmarks/solver/experiments/issue284_weighted_multisize/profiles.json.gz \
  --output /tmp/issue284-target-audit.json
```
