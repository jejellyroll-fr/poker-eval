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
iterations. HS-DCFR(30) uses a fixed horizon of 1,000. The end-to-end time
includes the solver process, its internal BR measurements, artifact export
and the separate certification process. The matched-wall table selects the
latest measured checkpoint fitting each budget, without interpolation.
Unavailable checkpoints and unreached targets remain explicit. Times are
host-specific. The summary records the host, source revision and binary hashes.

## Results

All 108 frozen profiles were independently certified. No run reached 0.1%,
0.01% or 0.005% of the initial pot by 1,000 iterations. Median certified
exploitability at 1,000 iterations, as a percentage of the initial pot,
was as follows.

| Board | CFR | DCFR | HS-DCFR(30) |
| --- | ---: | ---: | ---: |
| K9 | 3.788 | 3.231 | 3.321 |
| A7 | 5.344 | 5.360 | 5.370 |
| QJ | 3.618 | 3.056 | 3.129 |

These are medians over three different range samples. The native lane
reported peak RSS between 8.31 and 8.50 MiB. The archive retains solve and
BR time, certification process time, and the complete quality measurements.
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
