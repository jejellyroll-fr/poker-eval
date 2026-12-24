# Explicit Badacey and Badeucey profiles

```python
from pokereval import PokerEval

pe = PokerEval()
rank = pe.split_rank("badeucey_27_v1", ["As", "2d", "3h", "4c", "5s"])
result = pe.split_equity("badacey_a5_v1",
                         [["As", "2d", "3h", "4c"],
                          ["2s", "3d", "4h", "5c", "7s"]],
                         dead=["Ah", "Ad"])
sample = pe.split_equity("badeucey_27_v1",
                         [["As", "2d", "3h", "4c"],
                          ["2s", "3d", "4h", "5c", "7s"]],
                         samples=100000, seed=7351)
```

The two profiles use ace-low Badugi. Badacey uses unrestricted ace-to-five
for its five-card half. Badeucey uses deuce-to-seven with aces high. The rank
result contains independent components with values, directions, selected cards
and ace conventions. Values from different components cannot be compared.
`rank` also accepts these rule names. Incomplete rankings return
`insufficient_cards`. Neither profile requires an eight-or-better qualifier.

Equity accepts two through ten pockets of zero through five known cards. Missing
cards are dealt without replacement, excluding dead cards. Exact enumeration
is limited to 1,000,000 deals. Positive samples, up to 10,000,000, use a local
seeded generator. `share_units` divided by `denominator` gives each seat's
share. The `badugi_units` and `low_units` entries each use half of that
denominator. Units are integers, including for ties. Inputs beyond the exact
limit raise `NotImplementedError`. Invalid or overlapping cards raise
`ValueError`. The historical scalar API cannot represent two independently awarded halves.
Use `split_rank` and `split_equity` for the composite result. Badeucey scalar
evaluation now uses the correct 2-7 low fallback when no Badugi is available,
which can change the scalar value for such holdings. The profiles are not
accepted by the legacy `winners` method.

| Profile | Rank | Exact equity | Sampled equity | Legacy winners |
| --- | --- | --- | --- | --- |
| badacey_a5_v1 | yes | yes | yes | no |
| badeucey_27_v1 | yes | yes | yes | no |
