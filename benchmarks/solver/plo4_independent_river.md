# Independent PLO4 river time to target

This bounded campaign compares CFR, CFR+, and DCFR on three explicit weighted
HU river games. Each seat has four combos. The initial pot, equal stacks, board,
and pot-sized bet are defined by the named spots in `plo4_time_to_target.py`.
The tree has one bet size, no raises, no rake, and seat 1 acts first. The exact
combo weights are in `plo4_independent_river_fixtures.json`.

The Python evaluator enumerates compatible hole-card pairs, evaluates Omaha
showdowns independently, and maximizes each player's response by private hand
and information set. Quality is the sum of unilateral BR gains divided by two
and by the initial pot, expressed as a percentage. It is exact for these finite
ranges and this tree. It does not certify full ranges, other trees, or turn play.
The runner checks both native BR gaps against the independent result for every
frozen average policy.

Weighted range priors previously affected BR measurement without being enabled
in CFR training. The certification path now enables root priors for non-unit
weights and uses the equivalent vector CFR preset when needed. The native
integration test checks convergence on a fixture that exposed the discrepancy.

## Results

The table gives quality at 1,000 iterations and median solve seconds over three
repetitions. Each checkpoint starts a fresh solve. Seeds 11, 23, and 37 are timing
repetitions for these deterministic methods. Timings on this tiny workload are
noisy and should not be extrapolated to full ranges.

| Spot | Method | Quality (% pot) | Median solve (s) | 0.1% target |
| --- | --- | ---: | ---: | --- |
| k9_certified | CFR | 0.216024 | 0.008196 | Censored |
| k9_certified | CFR+ | 0.041948 | 0.008881 | 3/3 at 1,000 |
| k9_certified | DCFR | 0.147934 | 0.007666 | Censored |
| qj_wet | CFR | 0.284036 | 0.007571 | Censored |
| qj_wet | CFR+ | 0.122546 | 0.007928 | Censored |
| qj_wet | DCFR | 0.192365 | 0.008733 | Censored |
| 77_paired | CFR | 0.654717 | 0.008430 | Censored |
| 77_paired | CFR+ | 0.218529 | 0.008282 | Censored |
| 77_paired | DCFR | 0.445188 | 0.010354 | Censored |

At 0.05% only k9_certified CFR+ reached the target, with the same checkpoint
and timing. No run reached 0.01%. The observed bracket for both hits is
200–1,000 iterations. No interpolation is used. The archive contains all 81
native reports, tree manifests, frozen policies, and per-spot summaries with
solve, native BR, independent BR, process time, memory, and stopping reason.
The source revision for the native binary is `8fb9de120dbcf7610fb875e54afe58cb819814b3`.
The recorded environment is macOS arm64, Python 3.11.15, CPU reference, f64.
The binary and archive SHA-256 values are recorded in the summaries and below.

Archive SHA-256 `a56e6ce9f01a5fa453088e715941f56f5b72be299b33d675f6216cb8a68527a9`.

## Reproduce and audit

Build `pe-plo4-lane-a` from the revision above or a later revision, then run from
the repository root. Set `SOLVER` to the built executable. The output directory
must be new. Timings and binary hashes can vary across builds and machines.

```sh
cmake -S . -B /tmp/plo4-build -DCMAKE_BUILD_TYPE=Release -DENABLE_OPENMP=OFF -DBUILD_TESTS=OFF
cmake --build /tmp/plo4-build --target pe-plo4-lane-a -j 6
SOLVER=/tmp/plo4-build/tools/pe-plo4-lane-a
python3 -m benchmarks.solver.plo4_independent_river --solver "$SOLVER" \
  --suite benchmarks/solver/plo4_independent_river_fixtures.json \
  --checkpoints 50 200 1000 --source-revision "$(git rev-parse HEAD)" \
  --output-dir /tmp/plo4-campaign
python3 -m benchmarks.solver.audit_plo4_independent_river \
  benchmarks/solver/evidence/plo4_independent_river_v1.tar.gz
PE_PLO4_LANE_BINARY="$SOLVER" python3 -m unittest \
  tests.test_plo4_frozen_oracle benchmarks.solver.test_plo4_independent_river
```

This is a small-range baseline for #284. Larger reference boards, matched
sampled traversals, and historical comparisons remain separate campaigns.
