# Weighted single-range distributions v1

The installed `poker_range_distribution` module provides `capabilities()`,
`distribution(lines, ...)` for a weighted exchange stream and
`full_distribution(variant, board, ...)` for uniform physical hands. The
module checks the installed native distribution, ranking and feature API
versions before evaluating. Unsupported capabilities raise
`DistributionError` with a machine-readable `code`.

```python
from poker_range_distribution import full_distribution

result = full_distribution("plo5_hi_lo_8", ["3s", "4s", "5s"],
                           dead=["Ac"], hero=["Kh", "Kd", "Qh", "Jc", "Tc"])
print(result["high"]["shares"], result["low"]["shares"])
```

Classification needs a board. A preflop exchange stream and a full
enumeration without a 3-, 4- or 5-card board raise `DistributionError` with
code `street`.

For weighted inputs, pass the JSONL lines described in
[the exchange contract](range-exchange-v1.md) to `distribution`. Strategy
streams require the same evidence verifier as the exchange reader.
Frequency alone cannot supply mass. Optional Hero cards must be a complete
private hand and cannot overlap the board or public dead cards.

## Results

Counts include positive-mass, unblocked physical rows. Weights remain
unrounded. Each High category is mutually exclusive. Hi-Lo adds a separate
Low series for the best qualifying 5-, 6-, 7- or 8-high low and `no_low`.
Both series use the same denominator, including hands without a low.
High and Low can use different private cards. No pot shares or joint
equity are inferred.

The result includes the variant and Short Deck profile, denominator,
eligible count, excluded counts and diagnostics. Explicit streams count
public and conditional blockers before Hero blockers, then zero and unknown
weights. Full enumeration reports excluded physical identities, including
identities containing public cards, before Hero exclusions. The remaining
count in full enumeration refers to legal hands not yet processed.

`complete` means the supplied support was processed. Source coverage is
reported separately. `empty` has zero mass. `incomplete` indicates unknown
weights, and `cancelled` indicates the cancellation callback stopped work.
Partial weights and counts remain available for diagnosis, with shares set
to null for incomplete, cancelled and empty results. Invalid input raises
an error and does not return a partial result. Cancellation is checked
between batches. Reduce `batch_size` to shorten cancellation latency.

## Evaluation and resource bounds

Explicit high-only Omaha batches use the native hand-feature API. Hi-Lo
uses the native High and Low ranking APIs independently. Hold’em ranks the
combined cards and Short Deck uses the named profile. Full enumeration
uses bounded native chunks. For Omaha, the native path caches the best
five-card value for each possible private pair over all board triples,
then compares those pair values for each physical hand. It uses the
existing five-card evaluators. The cache and counters have fixed size.
The native call releases the GIL while processing a chunk.

The native chunk limit is 262,144 hands. The default is 65,536. Explicit
stream batches default to 1,024 and accept up to 8,192. Exchange duplicate
detection uses one bit per possible physical hand.

## Verification

Run `python -m pytest -q tests/test_python_range_distribution.py` with the
built or installed wheel on the Python path. The suite compares all 32
historical histograms, translating the prototype's strength-ordered bins
to the named categories used here. The synthetic reference file comes
from `262703a05c57a54445538c0d9216a85155c0e337` at
`docs/range-explorer/references.json`. Additional tests compare individual
native chunk ordinals with rank and feature results and exercise weights,
blockers, cancellation and empty support.

Run `python tools/benchmark_range_distribution.py` to measure complete PLO6
flop, turn and river in separate processes. RSS includes the interpreter
and loaded libraries. The recorded macOS arm64 results and source hashes
are in `docs/evidence/range-distribution-1311-macos-arm64.json`.

The native path was added after measuring 50,000 PLO6 flop hands through
the Python ranking API on macOS arm64. High alone took 0.099 seconds,
High and Low took 0.216 seconds, and the feature batch took 0.195 seconds.
The full-range native benchmark is recorded separately.

Focused native mutations for shared High/Low pairs, an omitted last private
card, missing no-Low mass and playing the board were each detected by the
distribution tests. The results are recorded in
`docs/evidence/range-distribution-1311-mutations.json`. The broader mutation
suite remains tracked by issue #1312.
