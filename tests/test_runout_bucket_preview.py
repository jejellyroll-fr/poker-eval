from dataclasses import replace

import pytest

from research.runout_locks.selector import resolve
from tests.test_wave2_runout_selector import example


def test_named_acceptance_requires_all_colliding_buckets():
    snapshot, selection = example()
    a, _, b = snapshot.decisions
    c = replace(a, infoset="third", turn="2d", river="3d", bucket="second")
    d = replace(c, infoset="fourth", turn="3d", river="2d")
    snapshot = replace(snapshot, decisions=(replace(a, bucket="first"), replace(b, bucket="first"),
                                            c, d), complete_buckets=True)
    one = replace(selection, mode="list", runouts=(("As", "Kh"), ("2d", "3d")))
    partial = resolve(snapshot, replace(one, accepted_buckets=("first",)))
    assert partial["rows"] == []
    assert partial["abstention_reasons"] == ["partial_abstract_bucket"]
    details = {r["bucket"]: r for r in partial["bucket_collision_details"]}
    assert details["first"]["accepted"]
    assert not details["second"]["accepted"]
    assert details["second"]["additional_rows"] == 1
    accepted = resolve(snapshot, replace(one, accepted_buckets=("second", "first")))
    assert len(accepted["rows"]) == 4
    assert accepted["detached_native_preview"]["eligible"]
    assert accepted == resolve(snapshot, replace(one, accepted_buckets=("first", "second")))
    with pytest.raises(ValueError, match="absent"):
        resolve(snapshot, replace(one, accepted_buckets=("unknown",)))


def test_preview_detects_shared_unbucketed_slots():
    snapshot, selection = example()
    a, _, b = snapshot.decisions
    snapshot = replace(snapshot, decisions=(a, replace(b, infoset=a.infoset)))
    one = replace(selection, mode="single", runouts=((a.turn, a.river),))
    result = resolve(snapshot, one)
    assert result["rows"]
    preview = result["detached_native_preview"]
    assert not preview["eligible"]
    assert preview["slot_conflicts"][0]["unselected_occurrences"][0]["turn"] == b.turn


def test_named_acceptance_never_expands_blocked_cards():
    snapshot, selection = example()
    a, _, b = snapshot.decisions
    snapshot = replace(snapshot, decisions=(replace(a, bucket="first"),
                                            replace(b, turn="2d", river="3d", bucket="first")),
                       complete_buckets=True)
    one = replace(selection, mode="single", runouts=((a.turn, a.river),),
                  dead=("2d",), accepted_buckets=("first",))
    result = resolve(snapshot, one)
    assert result["rows"] == []
    assert result["abstention_reasons"] == ["blocked_abstract_bucket"]
    assert result["bucket_collision_details"][0]["blocked_rows"] == 1
