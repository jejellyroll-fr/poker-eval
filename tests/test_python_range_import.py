"""Regression checks for explicit range-import dialects."""
from itertools import combinations
import math

import pytest
import poker_range_import as i
import poker_range_exchange as x
from test_python_range_exchange import header


def error(code, text, variant="plo4", **kwargs):
    with pytest.raises(i.RangeImportError) as caught:
        i.preview(text, variant, **kwargs)
    assert caught.value.code == code
    return caught.value


def test_omaha_pair_conventions_and_overlap():
    exact = i.preview("AA@1", "plo4", omaha_pairs="exactly_two")
    at_least = i.preview("AA@1", "plo4", omaha_pairs="at_least_two")
    assert exact.retained == 6768
    assert at_least.retained == 6961
    assert all(sum(c[0] == "A" for c in h.cards) == 2 for h in exact.hands)
    p = i.preview("AA@100,KK@50", "plo4", omaha_pairs="at_least_two",
                  overlap="max", blocked=["Js", "Ts", "9s"])
    assert (p.submitted, p.expanded, p.unique, p.blocked_count, p.retained) == (2, 13922, 13886, 1680, 12206)
    assert p.weight_sum == 916350
    assert p.overlap_count == 36
    error("pair_mode", "AA@100")
    error("pattern", "AK@1", omaha_pairs="at_least_two")


def test_holdem_aliases_percentages_and_order():
    p = i.preview("AKs@100,AKo@50,AA@100", "holdem")
    assert (p.retained, p.weight_sum) == (22, 1600)
    assert i.preview("AKs@100", "holdem", blocked=["As"]).retained == 3
    p = i.preview("AsKd@50%,KdAs@0.25", "holdem", overlap="max")
    assert p.retained == 1 and p.weight_sum == .5 and p.overlap_count == 1
    assert i.preview("AK@0.5", "holdem").weight_sum == 8
    error("duplicate_hand", "AK@1,AKs@1", "holdem")
    error("suffix", "AAs@1", "holdem")
    error("cards", "As2d@1", "short_deck")


def test_locations_and_invalid_suffixes_are_not_dropped():
    e = error("entry", "AsKd@1,\n", "holdem")
    assert (e.line, e.column) == (1, 8)
    e = error("cards", "AsKd@1\n  AKsBAD@2", "holdem")
    assert (e.line, e.column) == (2, 3)
    error("weight", "AKs@50%junk", "holdem")
    error("weight", "AKs@101%", "holdem")
    error("weight", "AKs@-1", "holdem")
    error("weight", "AsKd@0." + "0" * 324 + "1", "holdem")
    error("weight", "AsKd@0." + "0" * 323 + "5%", "holdem")
    assert i.preview("AsKd@0%", "holdem").zero_count == 1
    error("duplicate_card", "AsAs@1", "holdem")
    error("entry", "AKs@1,", "holdem")
    error("entry", "", "holdem")


def test_legacy_and_ppt_are_explicit():
    p = i.preview("AAxx:2.5", "plo4", dialect="legacy_colon_v1")
    assert p.retained == 6768 and p.weight_sum == 16920
    error("entry", "AAxx:2.5", dialect="manual_at_v1")
    error("cards", "AAxx@1", omaha_pairs="at_least_two")
    p = i.preview("AAxx:12", "plo4", dialect="ppt_match_counts_v1", blocked=["2c", "3d", "4h"])
    assert p.weight_kind == "match_count" and p.expanded == 6768 and p.retained == 5940
    error("weight", "AAxx:1.5", dialect="ppt_match_counts_v1")
    error("pattern", "AxAx:1", dialect="ppt_match_counts_v1")
    with pytest.raises(i.RangeImportError, match="weight_kind"):
        i.to_exchange(p, header("plo4"))
    h = header("plo4")
    lines = list(i.to_exchange(p, h, interpret_match_counts_as_mass=True))
    _, rows = x.read_exchange(lines)
    assert len(rows) == 5940 and rows[0].effective_weight == 12


def test_monker_suit_orbits_and_frequency_are_not_mass():
    error("suit_orbit", "(3K)(4A)\n0.826;2289.79", dialect="monker_rng_v1")
    p = i.preview("(3K)(4A)\n0.826;2289.79", "plo4", dialect="monker_rng_v1",
                  expand_monker_suits=True)
    assert p.retained == 12 and p.weight_kind == "action_frequency"
    assert p.metadata[0]["ev"] == 2289.79
    assert all(h.weight == .826 for h in p.hands)
    assert any(set(h.cards) == {"3d", "Kd", "4s", "As"} for h in p.hands)
    with pytest.raises(i.RangeImportError, match="weight_kind"):
        i.to_exchange(p, header("plo4"), interpret_match_counts_as_mass=True)
    error("monker_key", "(AA)(4K)\n0.5;2", dialect="monker_rng_v1", expand_monker_suits=True)
    error("weight", "(3K)(4A)\n1.1;2", dialect="monker_rng_v1", expand_monker_suits=True)
    error("monker_record", "(3K)(4A)", dialect="monker_rng_v1", expand_monker_suits=True)
    error("duplicate_hand", "(3K)(4A)\n0.5;2\n(4A)(3K)\n0.4;3",
          dialect="monker_rng_v1", expand_monker_suits=True)
    p = i.preview("(AK)(AK)\n0.5;-3", "plo4", dialect="monker_rng_v1", expand_monker_suits=True)
    assert p.retained == 6 and p.metadata[0]["ev"] == -3


def test_budget_precedes_expansion(monkeypatch):
    def forbidden(*args):
        raise AssertionError("expanded before budget check")
    monkeypatch.setattr(i, "_canonical", forbidden)
    error("budget", "AA@1", omaha_pairs="at_least_two", budget=10)
    error("budget", "AKs@1", "holdem", budget=3)
    error("budget", "(3K)(4A)\n0.5;2", dialect="monker_rng_v1",
          expand_monker_suits=True, budget=11)
    error("budget", "*@1", "plo6", budget=100)


def test_preview_export_blockers_and_zero():
    p = i.preview("AsKd@2,QsJd@0,AcKh@3", "holdem", blocked=["2c", "3d", "4h", "As"])
    assert (p.blocked_count, p.zero_count, p.retained, p.weight_sum) == (1, 1, 1, 3)
    h = header()
    with pytest.raises(i.RangeImportError, match="blocked"):
        i.to_exchange(p, h)
    h["context"]["public_dead"] = ["As"]
    _, rows = x.read_exchange(i.to_exchange(p, h))
    assert sorted(r.status for r in rows) == ["known", "zero"]
    assert sum(r.effective_weight for r in rows) == 3


def test_six_kk99_with_three_blocked():
    hands = ["KcKd9c9d", "KcKh9c9h", "KcKs9c9s",
             "KdKh9d9h", "KdKs9d9s", "KhKs9h9s"]
    p = i.preview(",".join(h + "@1" for h in hands), "plo4", blocked=["Kc", "Kd"])
    assert (p.unique, p.blocked_count, p.retained) == (6, 5, 1)
    p = i.preview(",".join(h + "@1" for h in hands), "plo4", blocked=["Kc"])
    assert (p.unique, p.blocked_count, p.retained) == (6, 3, 3)


@pytest.mark.parametrize("variant,width", [("plo4", 4), ("plo5", 5), ("plo6", 6)])
def test_rank_pattern_counts_and_width(variant, width):
    count, generate = i._rank_pattern("A", width, i._deck(variant), pair_mode="exactly_two")
    assert count == 6 * math.comb(48, width - 2)
    assert len(next(generate())) == width
    if count <= 1_000_000:
        p = i.preview("AA@1", variant, omaha_pairs="exactly_two")
        assert p.retained == count
    else:
        error("budget", "AA@1", variant, omaha_pairs="exactly_two")


def test_opt_ins_require_true_and_bad_headers_are_typed():
    error("suit_orbit", "(AK)\n0.5;2", "holdem", dialect="monker_rng_v1",
          expand_monker_suits="false")
    p = i.preview("AAxx:2", "plo4", dialect="ppt_match_counts_v1")
    with pytest.raises(i.RangeImportError, match="weight_kind"):
        i.to_exchange(p, header("plo4"), interpret_match_counts_as_mass="false")
    with pytest.raises(i.RangeImportError, match="header"):
        i.to_exchange(i.preview("AsKd@1", "holdem"), {})
    error("pattern", "AAAAAx:1", "plo6", dialect="ppt_match_counts_v1")
