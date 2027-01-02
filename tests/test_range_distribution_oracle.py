"""Independent five-card checks for the production distribution interfaces."""
from collections import Counter
from itertools import combinations
import random

import pytest
import poker_range_distribution as d
import poker_range_exchange as x
from range_distribution_oracle import classify
from test_python_range_exchange import header, lines, row
from test_python_range_distribution import MAPPING


def deck(profile=None):
    return [r + s for r in x.RANKS for s in x.SUITS if not profile or r in "6789TJQKA"]


@pytest.mark.parametrize("variant,profile", MAPPING.values())
@pytest.mark.parametrize("street", (3, 4, 5))
def test_restricted_native_against_independent_oracle(variant, profile, street):
    rng = random.Random(580 + street)
    cards = deck(profile)
    rng.shuffle(cards)
    board, pool = cards[:street], cards[street:street + 8]
    dead = cards[street + 8:]
    width = x.VARIANTS[variant][0]
    hands = list(combinations(sorted(pool, key=d._numeric), width))
    expected_high, expected_low = Counter(), Counter()
    for hand in hands:
        high, low = classify(variant, profile, hand, board)
        expected_high[high] += 1
        if low is not None:
            expected_low[low] += 1
    _, native = d._backend()
    chunk = native.range_distribution_chunk(d.PROFILES[profile] if profile else d.NATIVE[variant],
                                            list(map(d._numeric, board)),
                                            list(map(d._numeric, dead)), 0, 262144)
    assert chunk["processed"] == chunk["total"] == len(hands)
    assert chunk["high_counts"] == [expected_high[k] for k in d.HIGH]
    if expected_low:
        assert chunk["low_counts"] == [expected_low[k] for k in d.LOW]
    else:
        assert chunk["low_counts"] is None

    h = header(variant, profile)
    h["context"].update(board=board, street={3: "flop", 4: "turn", 5: "river"}[street])
    weighted = [row(list(hand), i + 1) for i, hand in enumerate(hands)]
    result = d.distribution(lines(h, *weighted), batch_size=3)
    weights_high, weights_low = Counter(), Counter()
    for i, hand in enumerate(hands):
        high, low = classify(variant, profile, hand, board)
        weights_high[high] += i + 1
        if low is not None:
            weights_low[low] += i + 1
    assert result["denominator"] == sum(range(1, len(hands) + 1))
    assert result["high"]["weights"] == {k: weights_high[k] for k in d.HIGH}
    if weights_low:
        assert result["low"]["weights"] == {k: weights_low[k] for k in d.LOW}


@pytest.mark.parametrize("variant,profile,hand,board,expected", [
    ("holdem", None, ["2c", "3d"], ["Ts", "Js", "Qs", "Ks", "As"], ("straight_flush", None)),
    ("plo4", None, ["2c", "3d", "4h", "5c"], ["Ts", "Js", "Qs", "Ks", "As"], ("high_card", None)),
    ("short_deck", "short_deck_trips_first_v1", ["As", "6d"], ["7c", "8h", "9s"], ("straight", None)),
    ("short_deck", "short_deck_straight_first_v1", ["As", "6d"], ["7c", "8h", "9s"], ("straight", None)),
    ("plo4_hi_lo_8", None, ["As", "2d", "Ks", "Qs"], ["3s", "4s", "5s"], ("flush", "5")),
    ("plo5_hi_lo_8", None, ["Kh", "5d", "Qd", "9c", "As"], ["2c", "3d", "4h", "5s", "8c"], ("straight", "5")),
    ("plo6", None, ["2d", "3c", "4h", "5c", "Ts", "Js"], ["7s", "8s", "9s"], ("straight_flush", None)),
    ("plo4_hi_lo_8", None, ["As", "Ad", "Ks", "Qs"], ["2c", "3d", "4h"], ("pair", "no_low")),
    ("plo4_hi_lo_8", None, ["As", "8d", "Ks", "Qs"], ["2c", "3d", "4h"], ("high_card", "8")),
])
def test_rule_examples(variant, profile, hand, board, expected):
    assert classify(variant, profile, hand, board) == expected
    p, _ = d._backend()
    assert d._classify(p, variant, profile, board, [hand]) == [expected]
    _, native = d._backend()
    dead = [c for c in deck(profile) if c not in hand and c not in board]
    chunk = native.range_distribution_chunk(d.PROFILES[profile] if profile else d.NATIVE[variant],
                                            list(map(d._numeric, board)),
                                            list(map(d._numeric, dead)), 0, 1)
    assert chunk["high_counts"][d.HIGH.index(expected[0])] == 1
    if expected[1] is not None:
        assert chunk["low_counts"][d.LOW.index(expected[1])] == 1


@pytest.mark.parametrize("check", range(12))
def test_exchange_and_distribution_checks(check):
    h = header()
    a, b = row(["As", "Kd"], 2), row(["Qs", "Jd"], 3)
    if check == 0:
        assert d.distribution(lines(h, a, b))["denominator"] == 5
    elif check == 1:
        with pytest.raises(d.DistributionError, match="duplicate_hand"):
            d.distribution(lines(h, a, row(["Kd", "As"])))
    elif check == 2:
        h["context"]["public_dead"] = ["As"]
        assert d.distribution(lines(h, a, b))["denominator"] == 3
    elif check == 3:
        assert d.distribution(lines(h, row(["As", "Kd"], 0)))["status"] == "empty"
    elif check == 4:
        with pytest.raises(d.DistributionError, match="duplicate_card"):
            d.distribution(lines(h, row(["As", "As"])))
    elif check == 5:
        with pytest.raises(d.DistributionError, match="cards"):
            d.distribution(lines(header("plo6"), row(["As", "Kd"])))
    elif check == 6:
        with pytest.raises(d.DistributionError, match="cards"):
            d.distribution(lines(header("short_deck", x.PROFILES[0]), row(["2s", "As"])))
    elif check == 7:
        assert d.distribution(lines(h, a, b), hero=["As", "Tc"])["denominator"] == 3
    elif check == 8:
        h["context"].update(conditional_exclusions=[{"when": "branch", "cards": ["Qs"]}],
                            active_conditions=["branch"])
        assert d.distribution(lines(h, a, b))["excluded_counts"]["public_or_conditional"] == 1
    elif check == 9:
        result = d.distribution(lines(h, a, b), batch_size=1)
        assert sum(result["high"]["shares"].values()) == pytest.approx(1)
        assert sorted(v for v in result["high"]["weights"].values() if v) in ([5], [2, 3])
    elif check == 10:
        h["short_deck_profile"] = x.PROFILES[0]
        with pytest.raises(d.DistributionError, match="profile"):
            d.distribution(lines(h, a))
    else:
        result = d.distribution(lines(h, a, b), cancelled=lambda: True)
        assert result["status"] == "cancelled" and result["high"]["shares"] is None


def test_typed_missing_backend(monkeypatch):
    import sys
    from types import SimpleNamespace
    monkeypatch.setitem(sys.modules, "pokereval", SimpleNamespace())
    with pytest.raises(d.DistributionError) as error:
        d.capabilities()
    assert error.value.code == "capability"


def test_reject_stale_native_batch(monkeypatch):
    from types import SimpleNamespace
    fake = SimpleNamespace(range_distribution_chunk=lambda *args: {
        "total": 1176, "next_offset": 0, "processed": 1})
    monkeypatch.setattr(d, "_backend", lambda: (None, fake))
    with pytest.raises(d.DistributionError) as error:
        d.full_distribution("holdem", ["Js", "Ts", "9s"])
    assert error.value.code == "backend"


def test_high_low_fields_are_distinct():
    h = header("plo4_hi_lo_8")
    h["context"]["board"] = ["3s", "4s", "5s"]
    result = d.distribution(lines(h, row(["As", "2d", "Ks", "Qs"])))
    assert result["high"]["counts"]["flush"] == 1
    assert result["low"]["counts"]["5"] == 1

@pytest.mark.parametrize("profile", x.PROFILES)
def test_short_trips_and_straight_categories(profile):
    p, native = d._backend()
    for hand, board, category in ((["As", "Ah"], ["Ad", "Kc", "Qd"], "trips"),
                                   (["As", "6d"], ["7c", "8h", "9s"], "straight"),
                                   (["As", "Ks"], ["Qs", "Js", "8s"], "flush")):
        assert d._classify(p, "short_deck", profile, board, [hand]) == [(category, None)]
        dead = [c for c in deck(profile) if c not in hand and c not in board]
        result = native.range_distribution_chunk(d.PROFILES[profile], list(map(d._numeric, board)),
                                                list(map(d._numeric, dead)), 0, 1)
        assert result["high_counts"][d.HIGH.index(category)] == 1


def test_invalid_width_and_unverified_evidence():
    from test_python_range_exchange import verify
    h = header()
    h["private_width"] = 4
    with pytest.raises(d.DistributionError) as error:
        d.distribution(lines(h, row(["As", "Kd"])))
    assert error.value.code == "exchange_width"
    h = header("holdem", strategy=True)
    with pytest.raises(d.DistributionError, match="evidence"):
        d.distribution(lines(h), verify_evidence=lambda *args: False)
    assert d.distribution(lines(h), verify_evidence=verify)["status"] == "empty"


def test_numeric_card_encoding():
    assert [d._numeric("As"), d._numeric("Ah"), d._numeric("Ad"), d._numeric("Ac")] == [51, 12, 25, 38]
