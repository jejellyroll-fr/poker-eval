"""Synthetic, independent checks for offline ordered river selection."""
from dataclasses import replace
from itertools import permutations

import pytest

from research.runout_locks.selector import (
    DECK,
    GAME,
    Action,
    Combo,
    Decision,
    Selection,
    Snapshot,
    projection_digest,
    exposure_digest,
    resolve,
    snapshot_from_port,
)
from research.strategic_constraints.solver_bridge import CampaignSolverV3Port
from research.runout_locks.native_projection import map_native_cards

D = "sha256:" + "1" * 64
S = "sha256:" + "2" * 64
B = "sha256:" + "3" * 64
FLOP = ("Ks", "9d", "6d")
HISTORY = (
    Action("BB", "flop", "check", "check"),
    Action("BTN", "flop", "check", "check"),
    Action("BB", "turn", "check", "check"),
    Action("BTN", "turn", "check", "check"),
    Action("BB", "river", "check", "check"),
    Action("BTN", "river", "bet:1pot", "bet", 100, 100),
)
LEGAL = (Action("BB", "river", "fold", "fold"),
         Action("BB", "river", "call", "call"),
         Action("BB", "river", "raise", "raise", 300, 200, to_call=100))
HAND = Combo("combo1", ("Ac", "Ad", "Qc", "Qd"), 0.1)


def test_suit_permutations_preserve_blockers_and_order():
    cards = ("Ac", "Ad", "Qc", "Qd", "Ks", "9d", "6d")
    for destination in permutations("cdhs"):
        inverse = tuple("cdhs"[destination.index(s)] for s in "cdhs")
        mapped = map_native_cards(cards, destination)
        assert map_native_cards(mapped, inverse) == cards
        assert len(set(mapped[:4]) & set(mapped[4:])) == 0
        assert [c[0] for c in mapped] == [c[0] for c in cards]
    for bad in (tuple("ccdh"), tuple("cdh"), "cdhs", ("c", "d", "h", "x")):
        with pytest.raises(ValueError, match="bijection"):
            map_native_cards(cards, bad)


def example():
    first = Decision("As", "Kh", HISTORY, "BB", "river-a", LEGAL, (HAND,))
    reverse = replace(first, turn="Kh", river="As", infoset="river-b")
    lead = replace(first, history=HISTORY[:4], actor="BTN", infoset="lead",
                   actions=(Action("BTN", "river", "fold", "fold"),))
    snapshot = Snapshot(FLOP, (reverse, lead, first), D, S, 4, B,
                        weight_definition="joint synthetic reach")
    selection = Selection("BB", HISTORY, D, S, 4, B)
    return snapshot, selection


def test_order_history_actor_and_batch():
    snapshot, selection = example()
    result = resolve(snapshot, selection)
    assert result["counts"]["candidates"] == 49 * 48
    assert result["counts"]["legal"] == 49 * 48
    assert result["counts"]["structural"] == 2
    assert result["counts"]["applied_locks"] == 0
    assert [(r["turn"], r["river"]) for r in result["rows"]] == [("As", "Kh"), ("Kh", "As")]
    singles = [resolve(snapshot, replace(selection, mode="single", runouts=(p,)))["rows"]
               for p in (("As", "Kh"), ("Kh", "As"))]
    batch = resolve(snapshot, replace(selection, mode="list", runouts=(("Kh", "As"), ("As", "Kh"))))
    assert batch["rows"] == singles[0] + singles[1] == result["rows"]
    assert batch["resolved_digest"] == result["resolved_digest"]
    assert resolve(replace(snapshot, decisions=snapshot.decisions[::-1]), selection) == result
    assert not resolve(snapshot, replace(selection, actor="BTN"))["rows"]
    assert not resolve(snapshot, replace(selection, history=HISTORY[:-1]))["rows"]
    altered = HISTORY[:-1] + (replace(HISTORY[-1], amount=99),)
    assert not resolve(snapshot, replace(selection, history=altered))["rows"]
    assert snapshot.decisions[0].turn == "Kh"


@pytest.mark.parametrize(("hands", "dead", "count"), [
    ((), (), 49 * 48),
    ((("Ac", "Ad", "Qc", "Qd"),), (), 45 * 44),
    ((("Ac", "Ad", "Qc", "Qd"), ("2c", "3c", "4c", "5c")), (), 41 * 40),
    ((("Ac", "Ad", "Qc", "Qd"), ("2c", "3c", "4c", "5c")),
     ("7c", "8c", "Tc", "Jc"), 37 * 36),
])
def test_card_counts_independent_enumeration(hands, dead, count):
    snapshot, selection = example()
    blocked = set(FLOP + dead + tuple(c for hand in hands for c in hand))
    brute = [(a, b) for a, b in permutations(DECK, 2) if a not in blocked and b not in blocked]
    result = resolve(snapshot, replace(selection, known_hands=hands, dead=dead))
    assert result["counts"]["legal"] == len(brute) == count


def test_invalid_cards_and_stale_identity():
    snapshot, selection = example()
    with pytest.raises(ValueError, match="duplicate"):
        resolve(snapshot, replace(selection, mode="single", runouts=(("As", "As"),)))
    with pytest.raises(ValueError, match="blocked"):
        resolve(snapshot, replace(selection, mode="single", runouts=(("As", "Kh"),), dead=("As",)))
    with pytest.raises(ValueError, match="overlaps flop"):
        resolve(snapshot, replace(selection, mode="single", runouts=(("Ks", "Kh"),)))
    with pytest.raises(ValueError, match="stale"):
        resolve(snapshot, replace(selection, generation=5))
    with pytest.raises(ValueError, match="stale"):
        resolve(snapshot, replace(selection, strategy_digest=D))
    invalid = replace(snapshot.decisions[0], combos=(Combo("bad", ("Ks", "Ac", "Ad", "Qc")),))
    with pytest.raises(ValueError, match="overlaps"):
        resolve(replace(snapshot, decisions=(invalid,)), selection)
    with pytest.raises(ValueError, match="bet exceeds pot"):
        resolve(snapshot, replace(selection, history=HISTORY[:-1] + (replace(HISTORY[-1], amount=101),)))


def test_abstract_bucket_refusal_and_explicit_expansion():
    snapshot, selection = example()
    a, _, b = snapshot.decisions
    snapshot = replace(snapshot, decisions=(replace(a, bucket="b"), replace(b, bucket="b")))
    one = replace(selection, mode="single", runouts=(("As", "Kh"),))
    with pytest.raises(ValueError, match="membership"):
        resolve(snapshot, one)
    snapshot = replace(snapshot, complete_buckets=True)
    refused = resolve(snapshot, one)
    assert refused["abstention_reasons"] == ["partial_abstract_bucket"]
    assert refused["rows"] == []
    accepted = resolve(snapshot, replace(one, whole_buckets=True))
    assert len(accepted["rows"]) == 2
    assert accepted["counts"]["extra_bucket_rows"] == 1
    assert accepted["bucket_collisions"] == ["b"]
    missing = resolve(snapshot, replace(one, whole_buckets=True, combo_ids=("combo1", "typo")))
    assert missing["rows"] == []
    assert missing["abstention_reasons"] == ["unmatched_combo_ids"]


def test_weight_and_combo_filters():
    snapshot, selection = example()
    result = resolve(snapshot, selection)
    assert result["mass"]["selected"] == pytest.approx(0.2)
    assert result["mass"]["excluded"] == pytest.approx(0.1)
    absent = resolve(snapshot, replace(selection, combo_ids=("not-present",)))
    assert absent["counts"]["structural"] == 2
    assert absent["rows"] == []
    assert absent["abstention_reasons"] == ["unmatched_combo_ids"]
    assert absent["unmatched_combo_ids"] == ["not-present"]
    partial = resolve(snapshot, replace(selection, combo_ids=("combo1", "missing")))
    assert partial["rows"] == []
    assert partial["unmatched_combo_ids"] == ["missing"]
    assert not partial["detached_native_preview"]["eligible"]
    assert resolve(snapshot, replace(selection, combo_ids=("combo1",)))["rows"] == result["rows"]
    unknown = resolve(replace(snapshot, weight_definition=None), selection)
    assert unknown["mass"]["selected"] is None
    zero = replace(snapshot, decisions=tuple(replace(d, combos=(replace(HAND, weight=0),))
                                            for d in snapshot.decisions))
    assert resolve(zero, selection)["mass"]["selected"] == 0
    with pytest.raises(ValueError, match="invalid reach"):
        bad = replace(snapshot.decisions[0], combos=(replace(HAND, weight=float("nan")),))
        resolve(replace(snapshot, decisions=(bad,)), selection)


def test_texture_requires_identified_provider():
    snapshot, selection = example()
    selection = replace(selection, mode="texture", textures=(7,))
    with pytest.raises(ValueError, match="identified"):
        resolve(snapshot, selection)

    def texture(board):
        return 7 if board[-2] == "As" else 8

    texture.identity = "synthetic-test-texture/v1"
    result = resolve(snapshot, selection, texture)
    assert [(r["turn"], r["river"]) for r in result["rows"]] == [("As", "Kh")]
    assert result["texture_provider"] == texture.identity


def test_reject_inconsistent_action_or_combo_identity():
    snapshot, selection = example()
    a, _, b = snapshot.decisions
    with pytest.raises(ValueError, match="action order"):
        resolve(replace(snapshot, decisions=(b, replace(a, infoset=b.infoset, actions=LEGAL[::-1]))), selection)
    bad = replace(a, infoset=b.infoset, combos=(Combo("combo1", ("2c", "3c", "4c", "5c")),))
    with pytest.raises(ValueError, match="inconsistent cards"):
        resolve(replace(snapshot, decisions=(b, bad)), selection)


def _port_example():
    decision = Decision("As", "Kh", HISTORY, "BB", "river-a", LEGAL[:2], (HAND,))
    game = {"players": ["BB", "BTN"], "root": "step0", "nodes": {
        "node": {"kind": "decision", "player": "BB", "infoset": "river-a",
                 "street": "river", "ordered_board": [*FLOP, "As", "Kh"],
                 "ordered_river_projection_digest": projection_digest(FLOP, decision),
                 "actions": [{"id": "fold", "child": "end"},
                             {"id": "call", "child": "end"}]},
        "end": {"kind": "terminal", "payoffs": {"BB": 0, "BTN": 0}},
    }, "ordered_river_rules": {"schema": "pe-ordered-river-rules/v1", "game": GAME,
                               "root_street": "flop", "flop": list(FLOP), "units": "integer_chips_added"}}
    for i, action in enumerate(HISTORY):
        child = f"step{i + 1}" if i + 1 < len(HISTORY) else "node"
        game["nodes"][f"step{i}"] = {
            "kind": "decision", "player": action.seat, "street": action.street,
            "infoset": f"prior-{i}", "actions": [{"id": action.id, "child": child}],
        }
    port = CampaignSolverV3Port({"game": game, "optimizer": {}})
    return port, decision, game


def test_existing_solver_port_projection():
    port, decision, game = _port_example()
    snapshot = snapshot_from_port(port, FLOP, {"node": decision}, {"base": 1}, {"policy": 1}, 4)
    selection = Selection("BB", HISTORY, snapshot.tree_digest, snapshot.strategy_digest, 4,
                          snapshot.baseline_digest)
    assert resolve(snapshot, selection)["counts"]["proposed_locks"] == 1
    with pytest.raises(ValueError, match="bound"):
        snapshot_from_port(port, FLOP, {"node": replace(decision, actions=LEGAL[:2][::-1])}, {}, {}, 4)
    with pytest.raises(ValueError, match="bound"):
        snapshot_from_port(port, FLOP, {"node": replace(decision, actor="BTN")}, {}, {}, 4)
    with pytest.raises(ValueError, match="board"):
        snapshot_from_port(port, FLOP, {"node": replace(decision, turn="Kh", river="As")}, {}, {}, 4)
    wrong = replace(decision, history=HISTORY[1:])
    game["nodes"]["node"]["ordered_river_projection_digest"] = projection_digest(FLOP, wrong)
    with pytest.raises(ValueError, match="history"):
        snapshot_from_port(port, FLOP, {"node": wrong}, {}, {}, 4)
    del game["ordered_river_rules"]
    with pytest.raises(ValueError, match="rules"):
        snapshot_from_port(port, FLOP, {"node": decision}, {}, {}, 4)


def test_bound_port_can_stage_native_lock():
    import os

    from research.runout_locks.locks import ComboPolicy, NativeLockStore

    library = os.environ.get("POKER_EVAL_SOLVER_LIBRARY")
    if not library:
        pytest.skip("native library required")
    port, decision, _ = _port_example()
    snapshot = snapshot_from_port(port, FLOP, {"node": decision}, {"base": 1}, {"policy": 1}, 4)
    selection = Selection("BB", HISTORY, snapshot.tree_digest, snapshot.strategy_digest, 4,
                          snapshot.baseline_digest, mode="single", runouts=(("As", "Kh"),))
    with NativeLockStore(library, snapshot) as store:
        receipt = store.apply(selection, ComboPolicy("test/v1", {("river-a", "combo1"): {"fold": .4, "call": .6}}))
        assert receipt["applied_combos"] == 1 and receipt["live_cfr"] is False
        assert store.native_locks()["river-a"] == pytest.approx((.4, .6))


def test_raise_descriptor_and_pot_limit_are_checked():
    from research.runout_locks.selector import _action, _port_action

    action = Action("BB", "river", "raise_to:350chips", "raise", 300, 200, to_call=100, committed=50)
    _action(action)
    _port_action(action)
    _port_action(replace(action, id="raise_by:200chips"))
    with pytest.raises(ValueError, match="amount differs"):
        _port_action(replace(action, id="raise_to:349chips"))
    with pytest.raises(ValueError, match="pot-limit"):
        _action(replace(action, amount=401))
    with pytest.raises(ValueError, match="requires an exact chip"):
        _port_action(replace(action, id="raise_to:1pot"))


def test_actor_known_hand_is_not_its_own_blocker():
    snapshot, selection = example()
    opponent = ("2c", "3c", "4c", "5c")
    decision = replace(snapshot.decisions[0], combos=(HAND, Combo("opponent", opponent)))
    snapshot = replace(snapshot, decisions=(decision,))
    selection = replace(selection, known_hands=(HAND.cards, opponent), actor_known_hand=HAND.cards)
    result = resolve(snapshot, selection)
    assert result["counts"]["legal"] == 1640
    assert [row["combo"] for row in result["rows"]] == [HAND.id]
    with pytest.raises(ValueError, match="one of the known hands"):
        resolve(snapshot, replace(selection, actor_known_hand=("7c", "8c", "Tc", "Jc")))


def test_all_in_without_stack_contract_is_rejected():
    from research.runout_locks.selector import _port_action

    with pytest.raises(ValueError, match="explicit stack contract"):
        _port_action(Action("BB", "river", "all_in_bet:50chips:no_reopen", "all_in", 50, 100))


def test_port_tree_is_stable_across_bound_study_weights():
    from research.runout_strategy_reports.lock_reconciliation import WEIGHT_DEFINITION
    port, decision, _ = _port_example()
    changed = replace(decision, combos=(replace(decision.combos[0], weight=0.05),))
    assert projection_digest(FLOP, decision) == projection_digest(FLOP, changed)
    def strategy(d):
        return {"ordered_river_exposure_digests": {
            "node": exposure_digest(FLOP, d, WEIGHT_DEFINITION)}}
    baseline = strategy(decision)
    scenario = strategy(changed)
    a = snapshot_from_port(port, FLOP, {"node": decision}, baseline, baseline, 4,
                           weight_definition=WEIGHT_DEFINITION)
    b = snapshot_from_port(port, FLOP, {"node": changed}, baseline, scenario, 5,
                           weight_definition=WEIGHT_DEFINITION)
    assert a.tree_digest == b.tree_digest
    assert a.strategy_digest == b.baseline_digest != b.strategy_digest
    with pytest.raises(ValueError, match="exposure"):
        snapshot_from_port(port, FLOP, {"node": changed}, baseline, baseline, 5,
                           weight_definition=WEIGHT_DEFINITION)


def test_bound_port_reconciles_different_exposures():
    from research.runout_strategy_reports.lock_reconciliation import (
        WEIGHT_DEFINITION, _card_index, reconcile_paired)
    from research.runout_strategy_reports.paired import DecisionKey, Evidence, Study
    port, decision, _ = _port_example()
    changed = replace(decision, combos=(replace(decision.combos[0], weight=0.05),))
    def strategy(d):
        return {"ordered_river_exposure_digests": {
            "node": exposure_digest(FLOP, d, WEIGHT_DEFINITION)}}
    base_strategy, scenario_strategy = strategy(decision), strategy(changed)
    a = snapshot_from_port(port, FLOP, {"node": decision}, base_strategy, base_strategy, 4,
                           weight_definition=WEIGHT_DEFINITION)
    b = snapshot_from_port(port, FLOP, {"node": changed}, base_strategy, scenario_strategy, 5,
                           weight_definition=WEIGHT_DEFINITION)
    selection = Selection("BB", HISTORY, a.tree_digest, a.strategy_digest, 4, a.baseline_digest,
                          mode="single", runouts=(("As", "Kh"),))
    key = DecisionKey(tuple((0 if x.seat == "BB" else 1, x.id) for x in HISTORY), 0,
                      tuple(map(_card_index, (*FLOP, "As", "Kh"))),
                      tuple(x.id for x in decision.actions))
    base = Study(a.tree_digest, a.strategy_digest, a.game, "chips", "average_policy",
                 (Evidence(key, 1, .1, 1, (.4, .6)),))
    scenario = replace(base, generation=b.strategy_digest,
                       rows=(Evidence(key, 1, .05, 1, (.4, .6)),))
    result = reconcile_paired(base, scenario, [key], a, b, selection, {"BB": 0, "BTN": 1},
                              complete_keys=[key])
    assert result["decisions"][0]["baseline"]["projected_exposure"] == .1
    assert result["decisions"][0]["scenario"]["projected_exposure"] == .05


def test_batched_port_history_matches_individual_bindings(monkeypatch):
    from research.runout_locks import selector

    port, first, game = _port_example()
    second = replace(first, turn="Kh", river="As", infoset="river-b")
    game["nodes"]["other"] = {
        **game["nodes"]["node"], "infoset": second.infoset,
        "ordered_board": [*FLOP, second.turn, second.river],
        "ordered_river_projection_digest": projection_digest(FLOP, second),
    }
    game["nodes"]["runouts"] = {"kind": "chance", "outcomes": [
        {"probability": .5, "child": "node"}, {"probability": .5, "child": "other"}]}
    game["nodes"]["step5"]["actions"][0]["child"] = "runouts"
    port = CampaignSolverV3Port({"game": game, "optimizer": {}})
    original = selector._port_history_targets
    calls = []

    def counted(p, history):
        calls.append(history)
        return original(p, history)

    monkeypatch.setattr(selector, "_port_history_targets", counted)
    batch = snapshot_from_port(port, FLOP, {"node": first, "other": second}, {}, {}, 4)
    assert calls == [HISTORY]
    calls.clear()
    singles = [snapshot_from_port(port, FLOP, {name: decision}, {}, {}, 4)
               for name, decision in (("node", first), ("other", second))]
    assert set(batch.decisions) == {s.decisions[0] for s in singles}
    assert calls == [HISTORY, HISTORY]
    assert original(port, HISTORY[:4]) == frozenset({"step4"})
    with pytest.raises(ValueError, match="history"):
        snapshot_from_port(port, FLOP, {"other": replace(second, history=HISTORY[:4])}, {}, {}, 4)

def test_native_texture_identity_binds_binary_contents(tmp_path, monkeypatch):
    from research.runout_locks import selector

    class Function:
        pass

    class Library:
        pe_board_texture_id = Function()

    monkeypatch.setattr(selector, "load_native_library", lambda path: (Library(), []))
    first, second = tmp_path / "first", tmp_path / "second"
    first.write_bytes(b"implementation one")
    second.write_bytes(b"implementation one")
    original = selector.NativeTextures(str(first))
    assert selector.NativeTextures(str(second)).identity == original.identity
    second.write_bytes(b"implementation two")
    assert selector.NativeTextures(str(second)).identity != original.identity


def test_native_texture_replacement_loads_the_hashed_image(tmp_path):
    import os
    import shutil
    import subprocess
    import sys
    from research.runout_locks import selector

    compiler = shutil.which("cc")
    if not compiler or sys.platform == "win32":
        pytest.skip("requires a Unix C compiler")
    source = tmp_path / "texture.c"
    library = tmp_path / ("texture.dylib" if sys.platform == "darwin" else "texture.so")
    replacement = tmp_path / ("replacement.dylib" if sys.platform == "darwin" else "replacement.so")
    def build(path, value):
        source.write_text(f"#include <stdint.h>\nuint64_t pe_board_texture_id(uint64_t x,int f) {{ return {value}; }}\n")
        subprocess.run([compiler, "-dynamiclib" if sys.platform == "darwin" else "-shared",
                        "-fPIC", str(source), "-o", str(path)], check=True)
    build(library, 1)
    first = selector.NativeTextures(str(library))
    build(replacement, 2)
    os.replace(replacement, library)
    second = selector.NativeTextures(str(library))
    board = ("As", "Ks", "Qs", "Js", "Ts")
    assert first(board) == 1 and second(board) == 2
    assert first.identity != second.identity
