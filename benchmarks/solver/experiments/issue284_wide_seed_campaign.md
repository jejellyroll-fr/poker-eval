# Repeated weighted PLO4 river campaign

This campaign extends the single-seed 19,000-combo study with three seeded
512-combo weighted, multi-size river games per board. It compares CFR, fixed
DCFR and HS-DCFR(30) on K9, A7 and QJ. Each checkpoint starts a fresh process.
The legal tree, weights, shared cards, normalization and certification contract
are specified in each seed's manifest and ranges archive. Every recorded
checkpoint has an independent exact BR certificate for its finite game.

The summary reports the first observed qualifying checkpoint. It gives
all-seed medians and paired speedups only when all seeds reach the target.
The solve-process time includes internal BR and export. End-to-end time adds
the independent certification process. Neither is a continuous crossing time.
Seeds vary the sampled ranges, so these results describe variation across
finite games and do not estimate solver sampling variance. The archive retains
hashes of frozen policies rather than the policies themselves.

Reproduce from the repository root with a Release build:

```sh
cmake -S . -B /tmp/poker-build-284-seeds -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTS=OFF -DBUILD_EXAMPLES=OFF
cmake --build /tmp/poker-build-284-seeds --target pe-plo4-lane-a pe-plo4-certify
python3 benchmarks/solver/plo4_wide_seed_campaign.py \
  --lane /tmp/poker-build-284-seeds/tools/pe-plo4-lane-a \
  --certify /tmp/poker-build-284-seeds/tools/pe-plo4-certify \
  --binary-revision "$(git rev-parse HEAD)" --width 512 --seeds 11 23 37 \
  --output /tmp/issue284-seeds
```

Use the revision actually used to build the binaries when resuming. Each seed
retains its manifest, ranges, checkpoint records and summary. The runner checks
manifest equality before resuming; the final summary validates the matched grid,
range generation, certificate identities and timing. Build and machine details
are recorded per seed. The supplied revision is caller-declared and the binary
hashes identify the actual executables.

These measurements do not certify full-range PLO4 quality, PLO5/PLO6, or
equivalence with an external solver. The 19,000-combo campaign remains a
separate study with a different seed and width.

## Published 512-combo results

`issue284_wide_seeds/seed_summary.json` summarizes 108 independently
certified checkpoints. Median exploitability at 1,000 iterations, as a
percentage of the initial pot, is shown below.

| Board | CFR | Fixed DCFR | HS-DCFR(30) |
| --- | ---: | ---: | ---: |
| K9 | 0.3303 | 0.2456 | 0.1622 |
| A7 | 0.2783 | 0.2388 | 0.1461 |
| QJ | 0.3035 | 0.2611 | 0.1551 |

None of the seeds reached 0.1%, 0.01% or 0.005% at an observed checkpoint.
Consequently no paired time-to-target speedup is reported for those targets.
The recorded quality at 1,000 iterations cannot establish a time to target.
