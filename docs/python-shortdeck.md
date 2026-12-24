# Explicit Short Deck profiles

```python
from pokereval import PokerEval

pe = PokerEval()
rule = "short_deck_trips_first_v1"
rank = pe.rank(rule, ["As", "Ad"], ["6s", "7d", "9h", "8c", "Ac"])
equity = pe.shortdeck_equity(rule, [["As", "Ad"], ["Kc", "Ks"]],
                             ["6s", "7d", "9h"])
sample = pe.shortdeck_equity("short_deck_straight_first_v1",
                             [["As", "Ad"], ["Kc", "Ks"]],
                             ["6s", "7d", "9h"], samples=100000, seed=7351)
```

Both rules use ranks six through ace, A-6-7-8-9 as the lowest straight, and
flushes above full houses. Trips outrank straights in the historical profile.
The straight-first profile reverses those two categories. Aces otherwise rank
high. Rank values are comparable only within one profile. The returned cards
identify one best five-card selection. The ranking API accepts five through
seven known cards. An incomplete holding returns `insufficient_cards`.

Equity accepts two through ten fully known two-card pockets, zero through five
board cards and optional dead cards. Unknown pocket cards are unsupported.
Zero samples enumerates every possible board. Positive samples use the supplied
unsigned 64-bit seed. Each `shares` entry contains an integer numerator and
denominator in seat order. Duplicate, unknown, out-of-deck or overlapping cards
are rejected. The historical `best("low", ...)` and `sdholdem` game remain
unchanged. Check `ranking_capabilities()` for the installed API.
