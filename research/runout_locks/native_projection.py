"""Check the river part of a bound selection against a native PLO4 manifest."""
from dataclasses import dataclass
from fractions import Fraction

from research.strategic_constraints.analysis_contract import canonical_digest
from .selector import _action, _cards, _port_action


@dataclass(frozen=True)
class NativeRiverBinding:
    manifest: dict
    seats: tuple[str, str]
    manifest_digest: str


def verify_native_river_projection(manifest, flop, decision, seats, *, manifest_digest):
    """Replay river actions from the native root and check the target layout.

    The ordered board and earlier streets must also be bound through
    snapshot_from_port. Native manifests contain an unordered board and no
    flop/turn action history or combo identities. The caller pins the digest
    of the complete manifest from its trusted tree producer.
    """
    if canonical_digest(manifest) != manifest_digest:
        raise ValueError("native manifest digest mismatch")
    if (manifest.get("schema") != "pe-plo4-river-tree/v1" or
            manifest.get("version") != 1 or manifest.get("seats") != 2 or
            manifest.get("pot_limit") is not True or not manifest.get("tree_hash")):
        raise ValueError("unsupported native PLO4 tree")
    if len(seats) != 2 or set(seats) != {"BB", "BTN"}:
        raise ValueError("native seat mapping must contain BB and BTN")
    board = (*flop, decision.turn, decision.river)
    native_board = manifest.get("board")
    if not isinstance(native_board, str) or _cards(board, 5) != _cards(tuple(native_board.split(",")), 5):
        raise ValueError("native board differs from projection")
    nodes = manifest.get("nodes", ())
    by_id = {node["id"]: node for node in nodes}
    if len(by_id) != len(nodes) or 0 not in by_id:
        raise ValueError("invalid native node identities")

    def number(value):
        try:
            return Fraction(str(value))
        except (ValueError, ZeroDivisionError) as error:
            raise ValueError("invalid native chip amount") from error

    def matches(node, action, edge):
        _action(action)
        _port_action(action)
        player = node["player"]
        if player not in (0, 1) or seats[player] != action.seat or action.street != "river":
            return False
        if edge["kind"] != action.kind or edge.get("all_in"):
            return False
        if action.kind in ("bet", "raise"):
            committed = number(node["round_contrib"][player])
            owed = max(Fraction(0), number(node["to_call"]) - committed)
            return (number(edge["amount"]) == action.amount and
                    number(node["pot"]) == action.pot_before and
                    committed == action.committed and owed == action.to_call)
        return action.kind in ("check", "fold", "call")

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
    return {"tree_hash": manifest["tree_hash"], "manifest_digest": manifest_digest,
            "node_id": node["id"], "path": node["path"],
            "action_ids": tuple(edge["id"] for edge in edges)}
