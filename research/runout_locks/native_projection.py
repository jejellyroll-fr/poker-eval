"""Check the river part of a bound selection against a native PLO4 manifest."""
from dataclasses import dataclass
from copy import deepcopy
from fractions import Fraction
import hashlib
import math
import struct

from research.strategic_constraints.analysis_contract import canonical_digest
from .selector import RoundedAction, StackAction, _action, _cards, _port_action


@dataclass(frozen=True)
class NativeRiverBinding:
    manifest: dict
    seats: tuple[str, str]
    manifest_digest: str
    ranges: tuple | None = None
    combo_indices: dict | None = None
    # Destination suits in cdhs order, mapping port cards to native cards.
    suit_map: tuple[str, str, str, str] | None = None


def _suit_map(suit_map):
    if suit_map is None:
        return tuple("cdhs")
    if (not isinstance(suit_map, (tuple, list)) or len(suit_map) != 4 or
            any(type(suit) is not str for suit in suit_map) or set(suit_map) != set("cdhs")):
        raise ValueError("suit map must be a bijection of cdhs")
    return tuple(suit_map)


def map_native_cards(cards, suit_map=None):
    """Map port cards to native suits using an explicit deck-wide bijection."""
    cards = tuple(cards)
    _cards(cards)
    mapping = dict(zip("cdhs", _suit_map(suit_map)))
    return tuple(card[0] + mapping[card[1]] for card in cards)


def verify_native_ranges(manifest, decision, seats, ranges, combo_indices, *, suit_map=None):
    prepared = prepare_native_ranges(manifest, seats, ranges)
    return verify_native_combo_slots(prepared, decision, seats, combo_indices, suit_map=suit_map)


def prepare_native_ranges(manifest, seats, ranges):
    """Verify complete weighted ranges and map projected hands to native slots.

    Rows are (four card tuple, weight) pairs in either input order. Native
    slots are sorted by the modern card mask, including zero-weight rows.
    """
    if len(ranges) != 2 or len(seats) != 2 or set(seats) != {"BB", "BTN"}:
        raise ValueError("native range seats differ")
    board = set(manifest["board"].split(","))
    ranks, suits = "23456789TJQKA", "cdhs"
    layouts = []
    hashes = []
    for seat, rows in enumerate(ranges):
        entries = []
        for cards, weight in rows:
            hand = _cards(tuple(cards), 4)
            if hand & board or isinstance(weight, bool) or not isinstance(weight, (int, float)):
                raise ValueError("invalid native range hand or weight")
            weight = float(weight)
            if not math.isfinite(weight) or weight < 0:
                raise ValueError("invalid native range weight")
            indices = sorted(ranks.index(c[0]) + 13 * suits.index(c[1]) for c in hand)
            mask = sum(1 << i for i in indices)
            entries.append((mask, indices, weight, frozenset(hand)))
        entries.sort(key=lambda entry: entry[0])
        if not entries or len({e[0] for e in entries}) != len(entries):
            raise ValueError("empty or duplicate native range")
        parts = [f"pe-plo4-weighted-range/v1|{len(entries)}|"]
        for _, indices, weight, _ in entries:
            cards_text = ",".join(map(str, indices))
            parts.append(f"[{cards_text}]:{struct.pack('>d', weight).hex()};")
        digest = "sha256:" + hashlib.sha256("".join(parts).encode("ascii")).hexdigest()
        declared = manifest["ranges"][seat]
        if (declared["player"] != seat or declared["hash"] != digest or
                declared["declared_combos"] != len(entries) or
                declared["live_combos"] != sum(e[2] > 0 for e in entries)):
            raise ValueError("native range hash or count differs")
        layouts.append(entries)
        hashes.append(digest)
    return layouts, tuple(hashes)


def verify_native_combo_slots(prepared, decision, seats, combo_indices, *, suit_map=None):
    layouts, hashes = prepared
    if (decision.actor not in seats or len({c.id for c in decision.combos}) != len(decision.combos)
            or set(combo_indices) != {c.id for c in decision.combos}):
        raise ValueError("native combo mapping differs from projection")
    entries = layouts[seats.index(decision.actor)]
    if len(set(combo_indices.values())) != len(combo_indices):
        raise ValueError("duplicate native combo slot")
    for combo in decision.combos:
        index = combo_indices[combo.id]
        if (type(index) is not int or not 0 <= index < len(entries) or
                entries[index][2] <= 0 or entries[index][3] != frozenset(map_native_cards(combo.cards, suit_map))):
            raise ValueError("native combo slot differs from holding")
    return {"range_hashes": hashes, "combo_indices": dict(sorted(combo_indices.items()))}


def prepare_native_river_projection(manifest, manifest_digest):
    """Verify and index a private copy once for a batch of projections."""
    manifest = deepcopy(manifest)
    if canonical_digest(manifest) != manifest_digest:
        raise ValueError("native manifest digest mismatch")
    if (manifest.get("schema") != "pe-plo4-river-tree/v1" or
            manifest.get("version") != 1 or manifest.get("seats") != 2 or
            manifest.get("pot_limit") is not True or not manifest.get("tree_hash")):
        raise ValueError("unsupported native PLO4 tree")
    nodes = manifest.get("nodes", ())
    by_id = {node["id"]: node for node in nodes}
    if len(by_id) != len(nodes) or 0 not in by_id:
        raise ValueError("invalid native node identities")
    return manifest, by_id, manifest_digest


def verify_native_river_projection(manifest, flop, decision, seats, *, manifest_digest, suit_map=None):
    """Replay river actions from the native root and check the target layout.

    The ordered board and earlier streets must also be bound through
    snapshot_from_port. Native manifests contain an unordered board and no
    flop/turn action history or combo identities. The caller pins the digest
    of the complete manifest from its trusted tree producer.
    """
    prepared = prepare_native_river_projection(manifest, manifest_digest)
    return verify_prepared_native_river_projection(prepared, flop, decision, seats, suit_map=suit_map)


def verify_prepared_native_river_projection(prepared, flop, decision, seats, *, suit_map=None):
    manifest, by_id, manifest_digest = prepared
    if len(seats) != 2 or set(seats) != {"BB", "BTN"}:
        raise ValueError("native seat mapping must contain BB and BTN")
    board = map_native_cards((*flop, decision.turn, decision.river), suit_map)
    native_board = manifest.get("board")
    if not isinstance(native_board, str) or _cards(board, 5) != _cards(tuple(native_board.split(",")), 5):
        raise ValueError("native board differs from projection")
    def number(value):
        try:
            return Fraction(str(value))
        except (ValueError, ZeroDivisionError) as error:
            raise ValueError("invalid native chip amount") from error

    def matches(node, action, edge):
        _action(action)
        _port_action(action)
        if isinstance(action, RoundedAction) and number(manifest.get("rounding_chip", 0)) != action.rounding_chip:
            return False
        player = node["player"]
        if player not in (0, 1) or seats[player] != action.seat or action.street != "river":
            return False
        if action.kind == "all_in":
            if (not isinstance(action, StackAction) or edge["kind"] != "all-in" or
                    edge.get("all_in") is not True or
                    number(node["stacks"][player]) != action.stack_before or
                    number(node["min_raise"]) != action.min_raise_before):
                return False
        elif edge["kind"] != action.kind or edge.get("all_in"):
            return False
        committed = number(node["round_contrib"][player])
        owed = max(Fraction(0), number(node["to_call"]) - committed)
        if (committed != action.committed or owed != action.to_call or
                (action.pot_before is not None and number(node["pot"]) != action.pot_before)):
            return False
        amount = number(edge["amount"])
        if action.kind == "all_in":
            return amount == action.amount and action.pot_before is not None
        if action.kind in ("bet", "raise"):
            return amount == action.amount and action.pot_before is not None
        if action.kind == "call":
            return amount == owed and (action.amount is None or amount == action.amount)
        return action.kind in ("check", "fold") and amount == 0 and action.amount in (None, 0)

    node = by_id[0]
    river_history = [action for action in decision.history if action.street == "river"]
    for action in river_history:
        if node.get("terminal") is not False:
            raise ValueError("native river history reaches a terminal")
        edges = [edge for edge in node["actions"] if matches(node, action, edge)]
        if len(edges) != 1 or edges[0]["child"] not in by_id:
            raise ValueError("native river history differs from projection")
        node = by_id[edges[0]["child"]]
    if (node.get("terminal") is not False or node.get("player") not in (0, 1) or
            seats[node["player"]] != decision.actor):
        raise ValueError("native target actor differs from projection")
    edges = node["actions"]
    if len(edges) != len(decision.actions) or not all(
            matches(node, action, edge) for action, edge in zip(decision.actions, edges)):
        raise ValueError("native target action order or amounts differ from projection")
    receipt = {"tree_hash": manifest["tree_hash"], "manifest_digest": manifest_digest,
            "node_id": node["id"], "path": node["path"],
            "action_ids": tuple(edge["id"] for edge in edges)}
    if suit_map is not None:
        receipt["port_to_native_suits_cdhs"] = _suit_map(suit_map)
    return receipt
