"""Tests for transactional compilation into real, detached v3 storage."""
from dataclasses import replace
import os

import pytest

from research.runout_locks.locks import (
    AggregateConstraint, ComboPolicy, LockConflict, NativeLockStore, NodePolicy,
    ObservedFrequency, PartialNode, StaleStore, TransactionCancelled,
    UnsupportedPolicy, _distribution,
)
from research.runout_locks.selector import Action, Combo, Decision, Selection, Snapshot

D, S, B = ("sha256:" + digit * 64 for digit in "123")
HISTORY = (
    Action("BB", "flop", "check", "check"),
    Action("BTN", "flop", "check", "check"),
    Action("BB", "turn", "check", "check"),
    Action("BTN", "turn", "check", "check"),
    Action("BB", "river", "check", "check"),
    Action("BTN", "river", "pot", "bet", 100, 100),
)
ACTIONS = (
    Action("BB", "river", "fold", "fold"),
    Action("BB", "river", "call", "call"),
    Action("BB", "river", "raise", "raise", 300, 200, to_call=100),
)
COMBOS = (Combo("a", ("Ac", "Ad", "Qc", "Qd")),
          Combo("b", ("2c", "3c", "4c", "5c")))


def example():
    a = Decision("As", "Kh", HISTORY, "BB", "first", ACTIONS, COMBOS)
    b = replace(a, turn="Kh", river="As", infoset="second")
    snapshot = Snapshot(("Ks", "9d", "6d"), (a, b), D, S, 4, B)
    selection = Selection("BB", HISTORY, D, S, 4, B)
    return snapshot, selection


def policy(names=("first", "second")):
    return ComboPolicy("explicit/v1", {
        (name, combo): dict(zip(("fold", "call", "raise"), probabilities))
        for name in names
        for combo, probabilities in (("a", (.2, .7, .1)), ("b", (.5, .4, .1)))
    })


def test_unbound_snapshot_requires_explicit_synthetic_mode():
    snapshot, _ = example()
    with pytest.raises(UnsupportedPolicy, match="bound port"):
        NativeLockStore("unused", snapshot)


@pytest.fixture
def store():
    path = os.environ.get("POKER_EVAL_SOLVER_LIBRARY")
    if not path:
        pytest.skip("set POKER_EVAL_SOLVER_LIBRARY to a built native solver library")
    snapshot, _ = example()
    with NativeLockStore(path, snapshot, allow_synthetic=True) as result:
        yield result


def test_native_layout_and_idempotence(store):
    _, selection = example()
    result = store.apply(selection, policy())
    assert result["applied_infosets"] == 2
    assert result["applied_combos"] == 4
    assert result["live_cfr"] is False
    # Native PE_VALUES_LOCKED is action-major, not combo-major.
    assert store.native_locks() == {
        "first": (.2, .5, .7, .4, .1, .1),
        "second": (.2, .5, .7, .4, .1, .1),
    }
    again = store.apply(selection, policy())
    assert again["applied_infosets"] == again["applied_combos"] == 0
    assert again["revision"] == result["revision"]


def test_missing_explicit_combo_aborts_entire_batch(store):
    _, selection = example()
    first = replace(selection, mode="single", runouts=(("As", "Kh"),), combo_ids=("a",))
    invalid = replace(selection, mode="single", runouts=(("Kh", "As"),), combo_ids=("b", "typo"))
    valid = ComboPolicy("valid", {("first", "a"): {"fold": 1., "call": 0., "raise": 0.}})
    with pytest.raises(UnsupportedPolicy, match="unmatched_combo_ids"):
        store.apply_batch([(first, valid), (invalid, policy(("second",)))])
    assert store.native_locks() == {}
    assert store.apply(first, valid)["revision"] == 1


def test_batch_matches_serial_and_replays_in_any_order(store):
    _, selection = example()
    one = replace(selection, mode="single", runouts=(("As", "Kh"),))
    two = replace(selection, mode="single", runouts=(("Kh", "As"),))
    requests = [(one, policy(("first",))), (two, policy(("second",)))]
    result = store.apply_batch(requests + requests[:1])
    assert result["applied_infosets"] == 2
    assert result["applied_combos"] == 4
    assert result["revision"] == 1
    assert result["live_cfr"] is False
    assert set(store.native_locks()) == {"first", "second"}
    snapshot, _ = example()
    with NativeLockStore(os.environ["POKER_EVAL_SOLVER_LIBRARY"], snapshot, allow_synthetic=True) as serial:
        for request, instruction in requests:
            serial.apply(request, instruction)
        assert store.native_locks() == serial.native_locks()
    replay = store.apply_batch(list(reversed(requests + requests[:1])))
    assert replay["batch_digest"] == result["batch_digest"]
    assert replay["entries"] == result["entries"]
    assert replay["applied_infosets"] == 0
    assert replay["revision"] == 1


def test_batch_conflict_and_cancellation_publish_nothing(store):
    _, selection = example()
    one = replace(selection, mode="single", runouts=(("As", "Kh"),))
    two = replace(selection, mode="single", runouts=(("Kh", "As"),))
    different = NodePolicy("different", {"first": PartialNode({"fold": .8}, "uniform_unfixed")})
    with pytest.raises(LockConflict):
        store.apply_batch([(two, policy(("second",))), (one, policy(("first",))), (one, different)])
    assert store.native_locks() == {}
    calls = 0
    def cancel():
        nonlocal calls
        calls += 1
        return calls == 5
    with pytest.raises(TransactionCancelled):
        store.apply_batch([(one, policy(("first",))), (two, policy(("second",)))], cancel=cancel)
    assert store.native_locks() == {}
    with pytest.raises(ValueError, match="empty"):
        store.apply_batch([])


def test_preserve_other_locks_and_reject_conflict(store):
    _, selection = example()
    one = replace(selection, mode="single", runouts=(("As", "Kh"),))
    store.apply(one, policy(("first",)))
    before = store.native_locks()
    two = replace(selection, mode="single", runouts=(("Kh", "As"),))
    store.apply(two, policy(("second",)))
    assert store.native_locks()["first"] == before["first"]
    changed = NodePolicy("different", {"first": PartialNode({"fold": .8}, "uniform_unfixed")})
    with pytest.raises(LockConflict):
        store.apply(one, changed)
    assert store.native_locks()["first"] == before["first"]


def test_partial_node_requires_explicit_residual(store):
    _, selection = example()
    one = replace(selection, mode="single", runouts=(("As", "Kh"),))
    node = PartialNode({"fold": .8}, "uniform_unfixed")
    store.apply(one, NodePolicy("node/v1", {"first": node}))
    assert store.native_locks()["first"] == pytest.approx((.8, .8, .1, .1, .1, .1))
    with pytest.raises(UnsupportedPolicy):
        store.apply(one, NodePolicy("node/v2", {"first": replace(node, residual="unknown")}))


def test_partial_node_keeps_other_combos_free(store):
    snapshot, selection = example()
    one = replace(selection, mode="single", runouts=(("As", "Kh"),), combo_ids=("a",))
    from research.runout_locks.selector import resolve
    preview = resolve(snapshot, one)["detached_native_preview"]
    assert preview["eligible"] and preview["free_combos"] == {"first": ["b"]}
    node = NodePolicy("node/v1", {"first": PartialNode({"fold": .8}, "uniform_unfixed")})
    assert store.apply(one, node)["applied_combos"] == 1
    assert store.native_locks()["first"] == pytest.approx((.8, -1., .1, -1., .1, -1.))
    storage = store._storage
    meta = storage.library.lib.pe_storage_meta(storage.pointer, storage.ids["first"]).contents
    assert meta.flags & 8 and not meta.flags & 1


@pytest.mark.parametrize("unsupported", [AggregateConstraint("aggregate"), ObservedFrequency("observed")])
def test_statistics_are_not_policies(store, unsupported):
    _, selection = example()
    with pytest.raises(UnsupportedPolicy):
        store.apply(selection, unsupported)
    assert store.native_locks() == {}


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -.1, 1.1, True])
def test_invalid_probabilities(bad):
    with pytest.raises(ValueError):
        _distribution((bad, .5), 2, 1)


def test_invalid_shape_and_sum():
    with pytest.raises(ValueError):
        _distribution((.5,), 2, 1)
    with pytest.raises(ValueError):
        _distribution((.4, .5), 2, 1)


def test_atomic_cancel_and_invalid_policy(store):
    _, selection = example()
    count = 0

    def cancel():
        nonlocal count
        count += 1
        return count == 4

    with pytest.raises(TransactionCancelled):
        store.apply(selection, policy(), cancel=cancel)
    assert store.native_locks() == {}
    invalid = policy()
    invalid.distributions[("second", "b")]["fold"] = 1
    with pytest.raises(ValueError):
        store.apply(selection, invalid)
    assert store.native_locks() == {}


def test_subset_locks_merge_and_shared_occurrences_are_refused():
    path = os.environ.get("POKER_EVAL_SOLVER_LIBRARY")
    if not path:
        pytest.skip("native library required")
    snapshot, selection = example()
    with NativeLockStore(path, snapshot, allow_synthetic=True) as store:
        one = replace(selection, mode="single", runouts=(("As", "Kh"),))
        subset = replace(one, combo_ids=("a",))
        def combo_policy(combo):
            return ComboPolicy("subset", {("first", combo): {"fold": .2, "call": .7, "raise": .1}})
        result = store.apply(subset, combo_policy("a"))
        assert result["applied_combos"] == 1
        assert store.native_locks()["first"] == (.2, -1., .7, -1., .1, -1.)
        assert store.apply(subset, combo_policy("a"))["applied_combos"] == 0
        other = replace(one, combo_ids=("b",))
        assert store.apply(other, combo_policy("b"))["applied_combos"] == 1
        assert store.native_locks()["first"] == (.2, .2, .7, .7, .1, .1)
        with pytest.raises(LockConflict):
            store.apply(subset, ComboPolicy("conflict", {("first", "a"): {"fold": 1., "call": 0., "raise": 0.}}))
    with NativeLockStore(path, snapshot, allow_synthetic=True) as batch:
        batch.apply_batch([(replace(one, combo_ids=(c,)), combo_policy(c)) for c in ("a", "b")])
        assert batch.native_locks()["first"] == (.2, .2, .7, .7, .1, .1)
    shared = replace(snapshot.decisions[1], infoset="first")
    snapshot = replace(snapshot, decisions=(snapshot.decisions[0], shared))
    one = replace(selection, mode="single", runouts=(("As", "Kh"),))
    with NativeLockStore(path, snapshot, allow_synthetic=True) as store:
        with pytest.raises(UnsupportedPolicy, match="shared infoset"):
            store.apply(one, policy(("first",)))
        assert store.native_locks() == {}


def test_stale_selection_and_live_attachment_refused(store):
    _, selection = example()
    with pytest.raises(ValueError, match="stale"):
        store.apply(replace(selection, generation=5), policy())
    with pytest.raises(UnsupportedPolicy, match="live CFR"):
        store.apply(selection, policy(), target="live_cfr")
    assert store.native_locks() == {}


def test_concurrent_publication_detected(store):
    _, selection = example()
    calls = 0

    def publish_other():
        nonlocal calls
        calls += 1
        if calls == 4:
            one = replace(selection, mode="single", runouts=(("As", "Kh"),))
            store.apply(one, policy(("first",)))
        return False

    with pytest.raises(StaleStore):
        store.apply(selection, policy(), cancel=publish_other)
    assert set(store.native_locks()) == {"first"}


def test_seeded_native_locks_and_closed_store():
    path = os.environ.get("POKER_EVAL_SOLVER_LIBRARY")
    if not path:
        pytest.skip("native library required")
    snapshot, selection = example()
    existing = {"second": (.1, .2, .8, .7, .1, .1)}
    store = NativeLockStore(path, snapshot, existing=existing, allow_synthetic=True)
    try:
        assert store.native_locks() == existing
        one = replace(selection, mode="single", runouts=(("As", "Kh"),))
        store.apply(one, policy(("first",)))
        assert store.native_locks()["second"] == existing["second"]
    finally:
        store.close()
    with pytest.raises(RuntimeError, match="closed"):
        store.native_locks()
    with pytest.raises(RuntimeError, match="closed"):
        store.apply(one, policy(("first",)))


def test_wrong_action_id_and_incomplete_policy_refused(store):
    _, selection = example()
    invalid = policy()
    invalid.distributions[("first", "a")] = {"fold": .2, "call": .7, "bet": .1}
    with pytest.raises(ValueError, match="legal actions"):
        store.apply(selection, invalid)
    incomplete = policy(("first",))
    with pytest.raises(ValueError, match="exactly"):
        store.apply(selection, incomplete)
    assert store.native_locks() == {}
