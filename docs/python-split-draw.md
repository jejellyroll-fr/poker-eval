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

Badacey plays both halves with the ace low: ace-low Badugi (4-3-2-A is the
best Badugi) and unrestricted ace-to-five for the five-card half. Badeucey
plays both halves with the ace high, as in the WSOP rules: ace-high Badugi
(5-4-3-2 is the best Badugi, and the ace is the worst Badugi card) and
deuce-to-seven for the five-card half. The rank result contains independent
components with values, directions, selected cards and ace conventions, and
`ranking_capabilities()` reports `badugi_ace` and `low_ace` for each profile.
Values from different components cannot be compared, and Badugi values of the
two profiles cannot be compared with each other.

Compatibility: builds without the #985 fix, the `v1.3.7` tag and every
earlier release included, ranked the Badeucey Badugi half with the ace low.
Badeucey Badugi values, selected Badugi cards, Badugi awards and equity shares
can therefore differ from those builds, for example `As 2h 3d 4c Ks` (now
K-4-3-2) against `2s 3c 4d 5h Kd` (5-4-3-2), where the second seat now scoops.
Values stored from older builds must not be compared with new ones. The fix
ships from 1.3.8. Builds made from the fixed sources before the version bump
still report 1.3.7, so the version alone is not proof: check that
`ranking_capabilities()["rules"]["badeucey_27_v1"]["profile"]["badugi_ace"]`
is `"high"`. C callers can test for the `BadugiEval_RankAceHigh` symbol. Badacey results are unchanged. The historical
`game_badeucy` scalar evaluator, draw optimizer and legacy enumeration use the
same ace-high Badugi ranking.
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
