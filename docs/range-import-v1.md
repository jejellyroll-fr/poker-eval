# Range import v1

The `poker_range_import` module ships with the existing `pypoker-eval` wheel.
Call `preview(text, variant, ...)` with an explicit dialect. It returns physical
hands and counts for submitted entries, expanded candidates, unique hands,
blocked hands, zero weights, retained hands and overlaps. `weight_sum` is the
sum of retained input weights in the declared units. It is not necessarily
reach or probability. Errors include a stable code, line and column. An invalid
entry rejects the entire import. To import a subset, select the desired complete
entries and preview that text explicitly.

## Supported grammar

| Dialect | Accepted input | Interpretation |
| --- | --- | --- |
| `manual_at_v1` | `AsKd@0.5`, `AKs@100`, `AKo@50`, `AK@1`, `AA@50%`, `*@1` | Relative mass. Decimal point is required. A percent divides by 100. |
| `legacy_colon_v1` | `AsKd:0.5`, `AKs:100`, `AAxx:2.5` | Relative mass. The suffix `x` denotes unspecified ranks, excluding the explicitly named ranks. `AAxx` means exactly two aces. |
| `ppt_match_counts_v1` | `AAxx:12`, `AsKdQhJc:3` | Integer match counts for explicit hands or rank patterns with trailing `x` wildcards. Only this subset is accepted. |
| `monker_rng_v1` | Two lines, `(3K)(4A)` then `0.826;2289.79` | Monker suit-grouped key, action frequency and signed EV. The key denotes a suit orbit. |

Manual and legacy entries are separated by commas or newlines. Card ranks are
uppercase and suits are lowercase `c d h s`. Hold’em and Short Deck support
pairs and two-rank shorthand with optional lowercase `s` or `o`. Omaha
supports explicit hands and pair shorthand. For Omaha pairs, callers must
choose `omaha_pairs="exactly_two"` or `"at_least_two"`. The latter includes
hands with three or four cards of that rank. Short Deck excludes ranks below 6.

The PPT subset does not parse arbitrary PPT expressions, macros or exports.
Legacy `AAxx` remains exactly-two semantics even when the manual Omaha pair
mode is at-least-two. Unsupported suffixes, ranges, and malformed records are
rejected with locations.

Monker parsing follows the two-line `.rng` record format documented by
PreflopAdvisor in [its range-file documentation](https://github.com/jejellyroll-fr/PreflopAdvisor/blob/7ffe79d517552ebc31bebeaf746f259e9fda9615/README.md#range-file-format). Parenthesized ranks share
a suit, and each other group has a different suit. Explicitly opt in with
`expand_monker_suits=True` to expand the distinct physical suit assignments.
This expansion is an assumption of suit symmetry and can be inappropriate
for a postflop node. The parser does not read `.mkr` trees or certify their
provenance. Supply verified native strategy rows and use the exchange strategy
adapter to export solver reach times action frequency. Raw Monker frequencies
cannot be exported as relative mass by this API.

## Overlap and budgets

The default `overlap="reject"` reports repeated physical hands, including
aliases in a different order. For manual, legacy and PPT inputs, `overlap="max"`
keeps the largest weight for each hand. Native Monker records always reject
overlap. The expansion budget is checked against the sum of candidate counts
before physical hands are allocated. The default is 1,000,000 candidates.
Blocked cards are removed after deduplication. Use the board, dead cards and
active conditional exclusions as the `blocked` argument.

```python
import poker_range_import as ranges

p = ranges.preview("AA@100,KK@50", "plo4", omaha_pairs="at_least_two",
                   overlap="max", blocked=["Js", "Ts", "9s"])
assert (p.retained, p.weight_sum) == (12206, 916350)
```

`to_exchange(preview, header)` requires a matching manual relative-mass
header and exactly the same blocked-card set. PPT counts require the additional
explicit `interpret_match_counts_as_mass=True` opt-in. The output uses the
versioned physical-hand exchange and contains no blocked hands. Zero-weight
hands remain present for diagnostics. Keep the original text and preview when
an audit of the submitted expressions is needed.

## Verification

Run `python -m pytest -q tests/test_python_range_import.py` against the
installed wheel. The suite covers 6,768 exactly-two and 6,961 at-least-two
PLO4 hands, overlapping classes, suit orbits, blocked hands, weight units and
expansion limits. The isolated mutation check is
`python tools/check_range_import_mutations.py --output artifacts/range-import-mutations.json`.
