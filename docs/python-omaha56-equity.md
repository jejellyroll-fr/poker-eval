# Python Omaha five- and six-card equity

The installed `PokerEval` APIs `poker_eval`, `calculate_range_equity` and
`calculate_multiway_equity` accept these explicit game names.

| Game | Pocket size | FPDB spelling |
|---|---:|---|
| `omaha5` | 5 | `omaha5` |
| `omaha6` | 6 | `omaha6` |
| `omaha85` | 5 | `omaha5_8` |
| `omaha86` | 6 | `omaha6_8` |

The short aliases `o5`, `o6`, `o85` and `o86` are also accepted.
High/low uses eight-or-better. Every high and low hand uses exactly two
private and three board cards. If no low qualifies, high wins the whole pot.
The existing `omaha` and `omaha8` routes retain their four-card behavior.

For these explicit variants, supply complete pockets. Range entries must be
concrete card strings, optionally followed by a weight such as
`AsKdQhJcTs{0.5}`. Five- and six-card shorthand expansion is not supported.
Blocked range entries are removed. A pocket of the wrong size is rejected.

```python
from pokereval import PokerEval

pe = PokerEval()
result = pe.calculate_range_equity(
    "omaha5_8",
    [["As5s9c9dJs{2}", "Ad5d8c8d7h"], ["KcKhQcQhJc"]],
    board_card_strings=["2c", "3d", "4h", "Ks", "Kd"],
)
print([seat["ev"] for seat in result["eval"]])
```

The concrete API accepts a board of up to five known cards and optional dead
cards. Missing board cards are dealt exhaustively by default or sampled with
`iterations` and `seed`. Range APIs use `num_board_cards_to_deal`,
`use_montecarlo`, `iterations` and `seed` for their dealing options.

The wheel test `tests/test_python_omaha56_routes.py` compares all three APIs
with an independent two-hole/three-board oracle. It covers decisive fifth
and sixth cards, high/low quartering, no low, three-way ties, blocked weighted
ranges, exact turn enumeration and seeded sampling. The direct API reports
integer thousandths, so its comparisons allow rounding at that scale.
