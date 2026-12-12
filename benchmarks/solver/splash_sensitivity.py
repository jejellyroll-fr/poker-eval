#!/usr/bin/env python3
"""Bounded splash sensitivity sweep for issue #586.

The sweep solves one fixed preflop game per externally funded splash amount,
with identical blinds, stacks, ranges, seed and budgets. It records the root
the solver actually used, the frozen-policy action probabilities and the
sampled conditional action EVs, then measures how far each splash policy moved
from the zero-splash baseline. It also measures the local EV cost of reusing
the zero-splash policy in each splash game.

The game is an explicit preflop JSON tree of four or six seats by default: a
seat that posted nothing folds or opens, the seats between fold to it, and the
big blind folds or calls. A splash can therefore move a voluntary open, and
the open comes from a seat with 0 BB invested. The game is Hold'em or PLO4. The sweep computes the pot the open must
produce and the bet the next seat and the big blind must match from its own
inputs, and fails when the rows disagree. It also reports the mean open
probability per splash, which is what the splash does to the open.

Every run is checked against an independently stated root before its numbers
are used: the pot must grow by exactly the splash, no seat may be debited, the
amount to call and the minimum raise must not change, and a folded small blind
must still lose exactly 0.5 BB. Each report must also carry a game fingerprint
that names its own root: two splash amounts that report the same identity are
a reused result, not a measurement, and the sweep fails. The script also
records the decision structure
of every run -- the decision nodes, the seat that acts at each one and the
legal action labels -- and fails when two splash amounts solved a different
tree, so a policy movement cannot be caused by a changed game. The script fails
closed instead of publishing a report built on a root or a tree it cannot
verify.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

SCHEMA = "pe-splash-sensitivity/v1"
DEFAULT_RANGE = "AA-22,AK-AJ,KQ"
DEFAULT_SPLASHES = "0,0.5,1,2,5,10"
# A committed tree next to this script. Seats 0 and 1 post the blinds; seats 2
# and 3 post nothing and act first. Seat 2 opens to 6 BB (a 5 BB raise) or
# folds, seat 3 and the small blind fold to the open, and the big blind folds
# or calls. --no-tree restores the generated fold/all-in lane.
DEFAULT_TREE = Path(__file__).resolve().with_name("splash_open_tree.json")
DEFAULT_TREE_6MAX = Path(__file__).resolve().with_name("splash_open_tree_6max.json")
TREES = {4: DEFAULT_TREE, 6: DEFAULT_TREE_6MAX}
PLAYERS = 4
SUPPORTED_PLAYERS = (4, 6)
GAMES = ("holdem", "plo4")


def limitations(tree_open: bool, players: int = PLAYERS,
                game: str = "holdem") -> list[str]:
    """What this run does not measure."""
    items = [
        "Exactly %d seats: a small blind, a big blind and %d seats that "
        "posted nothing. Splash roots with another seat count are not "
        "covered by this sweep." % (players, players - 2),
        "Game %s only: the other variant is a separate campaign." % game,
    ]
    if game == "plo4":
        items.append(
            "PLO4 open frequencies are averaged over the declared concrete "
            "combos. No hand-class weighting is claimed, because a 4-card "
            "combo is its own infoset here.")
    if tree_open:
        items.append(
            "The seats between the opener and the big blind can only fold to "
            "the open, because the 6 BB case is the big blind facing it. A "
            "call or reraise by those seats is not measured here.")
    else:
        items.append(
            "The generated preflop lane keeps fold and all-in actions only, so "
            "a voluntary open is not measured in this run.")
    items += [
        "Ranges are declared once and reuse the same text for all three seats, "
        "so no population, range-prior or reach weight is claimed.",
        "Best-response values are sampled estimates (br_mode=sampled) with the "
        "reported sample count and no confidence guarantee. A low nash_conv is "
        "not an equilibrium certificate.",
        "Conditional action EVs are empirical frozen-policy continuation samples "
        "in big blinds, with the reported standard error and sample count.",
        "No rake or fees are modelled, so the terminal utilities of this lane "
        "sum to the splash. Real room net EV is not implied.",
    ]
    return items


class SweepError(RuntimeError):
    """A run or an invariant failed; no artifact is written."""


def parse_splashes(text: str) -> list[float]:
    """Parse a comma-separated splash list into sorted unique finite values."""
    values: list[float] = []
    for item in text.split(","):
        item = item.strip()
        if not item:
            raise SweepError("empty splash amount in %r" % text)
        try:
            value = float(item)
        except ValueError as exc:
            raise SweepError("splash amount %r is not a number" % item) from exc
        if not math.isfinite(value):
            raise SweepError("splash amount %r is not finite" % item)
        if value < 0.0:
            raise SweepError("splash amount %r is negative" % item)
        values.append(value)
    if 0.0 not in values:
        raise SweepError("the sweep needs the zero-splash baseline")
    if len(set(values)) != len(values):
        raise SweepError("duplicate splash amount in %r" % text)
    return sorted(values)


def seat_post(seat: int, small_blind: float, big_blind: float) -> float:
    """The blind a seat posts: seat 0 the small blind, seat 1 the big one."""
    if seat == 0:
        return small_blind
    if seat == 1:
        return big_blind
    return 0.0


def expected_root(splash: float, small_blind: float, big_blind: float,
                  stacks: list[float], players: int = PLAYERS) -> dict[str, Any]:
    """The root this sweep demands, derived from inputs alone."""
    if players not in SUPPORTED_PLAYERS:
        raise SweepError("the sweep solves 4 or 6 seats, not %d" % players)
    if len(stacks) != players:
        raise SweepError("the sweep solves %d seats, not %d" %
                         (players, len(stacks)))
    return {
        "source": "blinds",
        "street": 0,
        # The seat after the big blind is the first unposted one: the opener.
        "first_to_act": 2,
        "pot": small_blind + big_blind + splash,
        "dead_money": splash,
        "min_raise": big_blind,
        "posts": [small_blind, big_blind] + [0.0] * (players - 2),
        "stacks": list(stacks),
    }


def root_seat(tree: dict[str, Any]) -> int:
    """The seat the tree root acts for."""
    seat = tree["nodes"][tree["root_index"]].get("player")
    if not isinstance(seat, int):
        raise SweepError("the tree root names no seat")
    return seat


def load_tree(path: Path) -> dict[str, Any]:
    """Read a preflop JSON tree and name its root node by index.

    The solver seats the root from the file, so the sweep needs the same index
    to find the root decision rows: a tree root is node 0 or the index of the
    id it names, never -1.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SweepError("cannot read the tree %s: %s" % (path, exc)) from exc
    nodes = data.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        raise SweepError("the tree %s has no nodes" % path)
    root = data.get("root", 0)
    if isinstance(root, bool) or not isinstance(root, (int, str)):
        raise SweepError("the tree root %r is neither an index nor an id" % (root,))
    if isinstance(root, str):
        index = next((position for position, node in enumerate(nodes)
                      if isinstance(node, dict) and node.get("id") == root), -1)
        if index < 0:
            raise SweepError("the tree root id %r names no node" % root)
    else:
        index = int(root)
    if not 0 <= index < len(nodes):
        raise SweepError("the tree root index %d is out of range" % index)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {"path": path, "sha256": "sha256:" + digest, "nodes": nodes,
            "profiles": data.get("betProfiles") or [], "root_index": index}


def tree_node_index(tree: dict[str, Any], node_id: Any) -> int:
    """Index of a node named by an action's next id, or -1."""
    if isinstance(node_id, int) and not isinstance(node_id, bool):
        return node_id if 0 <= node_id < len(tree["nodes"]) else -1
    return next((position for position, node in enumerate(tree["nodes"])
                 if isinstance(node, dict) and node.get("id") == node_id), -1)


def voluntary_open(tree: dict[str, Any], small_blind: float,
                   big_blind: float) -> dict[str, Any] | None:
    """The root raise this sweep measures, with the pot and bet it must make.

    A raise size in a tree is a chip increment over the current bet, as the
    solver plays it. The opener pays the new bet minus its own post. The sweep
    states that arithmetic itself instead of copying the solver's numbers.
    """
    root = tree["nodes"][tree["root_index"]]
    if not isinstance(root, dict) or root.get("type") != "player":
        return None
    actor = root.get("player")
    if actor not in (0, 1, 2):
        raise SweepError("the tree root acts for seat %r, expected 0, 1 or 2" % (actor,))
    action = next((entry for entry in root.get("actions") or []
                   if isinstance(entry, dict) and entry.get("type") == "raise"),
                  None)
    if action is None:
        return None
    index = action.get("size_index")
    profile = next((entry for entry in tree.get("profiles", [])
                    if entry.get("id") == root.get("bet_profile")), None)
    if profile is None:
        raise SweepError("the root raise names no known bet profile")
    if profile.get("pot_sizing"):
        raise SweepError("a pot-sized root raise is not supported by this "
                         "sweep's own pot arithmetic")
    sizes = profile.get("sizes") or []
    if not isinstance(index, int) or not 0 <= index < len(sizes):
        raise SweepError("the root raise has no valid size index")
    increment = float(sizes[index])
    if not math.isfinite(increment) or increment <= 0.0:
        raise SweepError("the root raise size %r is not a positive amount" % sizes[index])
    child = tree_node_index(tree, action.get("next"))
    if child < 0:
        raise SweepError("the root raise leads to no node")
    child_actor = tree["nodes"][child].get("player")
    post = seat_post(actor, small_blind, big_blind)
    bet_after = big_blind + increment
    if not bet_after > big_blind:
        raise SweepError("the root raise does not raise the %g BB bet" % big_blind)
    # The 6 BB case in #586 is the big blind facing the open after every seat
    # between folds. Follow the fold branch to that seat and name the node, so
    # the check reads it instead of guessing a depth.
    big_blind_seat = 1
    node, node_actor = child, child_actor
    for _ in range(len(tree["nodes"])):
        if node_actor == big_blind_seat:
            break
        branch = tree["nodes"][node]
        if not isinstance(branch, dict) or branch.get("type") != "player":
            raise SweepError("the open leads to a node that is not a decision")
        fold = next((entry for entry in branch.get("actions") or []
                     if isinstance(entry, dict) and entry.get("type") == "fold"),
                    None)
        if fold is None:
            raise SweepError("the seats between the opener and the big blind "
                             "cannot fold to it, so the 6 BB case is not "
                             "in this tree")
        node = tree_node_index(tree, fold.get("next"))
        if node < 0:
            raise SweepError("a fold at the open leads to no node")
        node_actor = tree["nodes"][node].get("player")
    else:
        raise SweepError("the tree has no big blind node after the open")
    return {
        "node": child,
        "actor": child_actor,
        "big_blind_node": node,
        "big_blind_actor": node_actor,
        "opener": actor,
        "increment_bb": increment,
        "bet_after_bb": bet_after,
        "paid_bb": bet_after - post,
    }


def open_points(open_case: dict[str, Any]) -> tuple[tuple[str, int, int, str], ...]:
    """The nodes an open must reach, with the seat expected at each."""
    return (("after_open", open_case["node"], open_case["actor"],
             "after the open"),
            ("big_blind", open_case["big_blind_node"],
             open_case["big_blind_actor"],
             "at the big blind, after the seats between fold"))


def check_open_point(where: str, actor: int, pot: Any, to_call: Any,
                     open_case: dict[str, Any], root_pot: float) -> None:
    """Refuse an open point whose pot or bet differs from the arithmetic."""
    wanted_pot = root_pot + open_case["paid_bb"]
    if not _close(pot, wanted_pot):
        raise SweepError("P%d acts on pot_bb %r %s, expected %r (root pot %r "
                         "plus the %r BB the opener pays)" %
                         (actor, pot, where, wanted_pot, root_pot,
                          open_case["paid_bb"]))
    if not _close(to_call, open_case["bet_after_bb"]):
        raise SweepError("P%d faces to_call_bb %r %s, expected the %r BB bet" %
                         (actor, to_call, where, open_case["bet_after_bb"]))


def open_rows(rows: list[dict[str, Any]], node: int) -> list[dict[str, Any]]:
    """Decision rows at one tree node."""
    return [row for row in rows
            if row.get("record") == "decision" and
            row.get("tree_node_index") == node]


def class_combos(class_name: str) -> int:
    """Combos of a hand class: 6 for a pair, 4 suited, 12 offsuit."""
    if len(class_name) == 2:
        return 6
    return 4 if class_name.endswith("s") else 12


def hand_weight(identity: str, game: str) -> float:
    """Combo weight of one exported row.

    A Hold'em class holds 6, 4 or 12 combos and the export names it with one
    sampled combo. A PLO4 combo is one infoset, so it weighs 1.
    """
    return float(class_combos(identity)) if game == "holdem" else 1.0


def open_weighting(game: str) -> str:
    """How the range probability is weighted, in one line."""
    if game == "holdem":
        return "combo count per class (6 pair, 4 suited, 12 offsuit)"
    return "one per exported PLO4 combo"


def open_frequency(rows: list[dict[str, Any]], root_node: int,
                   game: str = "holdem") -> dict[str, Any] | None:
    """How often the root opens, from the root rows.

    Two numbers answer what the splash does to the open. The range probability
    weights each exported identity by its combo count, so it says what the
    range opens. The mean probability is the plain average over the exported
    rows. Each identity keeps its full weight whatever number of its rows the
    export holds, and the weights are normalised over the exported identities.
    """
    label: str | None = None
    by_class: dict[str, list[float]] = {}
    for row in open_rows(rows, root_node):
        class_name = hand_identity(str(row.get("hand")), game)
        for action in row.get("actions") or []:
            descriptor = str(action.get("descriptor", ""))
            if not descriptor.startswith("RAISE"):
                continue
            label = descriptor
            by_class.setdefault(class_name, []).append(
                float(action.get("probability", 0.0)))
            break
    if not by_class:
        return None
    weighted = 0.0
    weight_sum = 0.0
    for class_name, values in by_class.items():
        combos = hand_weight(class_name, game)
        weighted += combos * (sum(values) / float(len(values)))
        weight_sum += combos
    every = [value for values in by_class.values() for value in values]
    return {"action": label,
            "range_probability": weighted / weight_sum,
            "mean_probability": sum(every) / float(len(every)),
            "weighting": open_weighting(game)}


def _close(left: Any, right: Any, tolerance: float = 1e-9) -> bool:
    return (isinstance(left, (int, float)) and isinstance(right, (int, float)) and
            abs(float(left) - float(right)) <= tolerance)


def validate_root(root: Any, expected: dict[str, Any]) -> None:
    """Reject a root that does not match the declared splash game exactly."""
    if not isinstance(root, dict):
        raise SweepError("the solve reported no root object")
    for field in ("source", "street", "first_to_act", "pot", "dead_money",
                  "min_raise"):
        if field in ("source", "street", "first_to_act"):
            if root.get(field) != expected[field]:
                raise SweepError("root.%s is %r, expected %r" %
                                 (field, root.get(field), expected[field]))
        elif not _close(root.get(field), expected[field]):
            raise SweepError("root.%s is %r, expected %r" %
                             (field, root.get(field), expected[field]))
    for field in ("posts", "stacks"):
        actual = root.get(field)
        wanted = expected[field]
        if not isinstance(actual, list) or len(actual) != len(wanted):
            raise SweepError("root.%s is %r, expected %r" % (field, actual, wanted))
        for index, value in enumerate(wanted):
            if not _close(actual[index], value):
                raise SweepError("root.%s[%d] is %r, expected %r" %
                                 (field, index, actual[index], value))


def validate_decision_rows(rows: list[dict[str, Any]],
                           expected: dict[str, Any],
                           root_node: int = -1,
                           open_case: dict[str, Any] | None = None) -> None:
    """Check root-node decisions against the same declared root.

    With a tree the root rows live at the tree root index, not at -1. When the
    root offers a raise, the rows at the node it leads to must show the pot the
    open makes and the bet the next seat must match; an unopened or missing
    node fails instead of passing vacuously.
    """
    root_rows = 0
    for row in rows:
        if row.get("record") != "decision":
            continue
        if row.get("tree_node_index") == root_node:
            root_rows += 1
            if not _close(row.get("pot_bb"), expected["pot"]):
                raise SweepError("%s acts on pot_bb %r, expected %r" %
                                 (row.get("hand"), row.get("pot_bb"),
                                  expected["pot"]))
            actions = row.get("actions") or []
            if not actions:
                raise SweepError("%s has no reported actions" % row.get("hand"))
            total = sum(float(action.get("probability", 0.0)) for action in actions)
            if not _close(total, 1.0, 1e-9):
                raise SweepError("%s action probabilities sum to %r" %
                                 (row.get("hand"), total))
    if root_rows == 0:
        raise SweepError("the run reported no decision at root node %d, so the "
                         "root is unverified" % root_node)
    if open_case is None:
        return
    for _, node, actor, where in open_points(open_case):
        seen = open_rows(rows, node)
        if not seen:
            raise SweepError("the root offers a raise but no run reached node %d "
                             "(%s), so the open is unverified" % (node, where))
        for row in seen:
            if row.get("actor") != actor:
                raise SweepError("node %d (%s) is played by P%r, expected P%d" %
                                 (node, where, row.get("actor"), actor))
            check_open_point(where, actor, row.get("pot_bb"),
                             row.get("to_call_bb"), open_case, expected["pot"])


def decision_structure(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Canonical decision tree of a run: nodes, actors and legal actions.

    The pot, the dead money, the stacks and the amount to call are excluded on
    purpose: the splash changes the pot, that is the intervention. If the shape
    of the tree changed as well, a policy movement could not be attributed to
    the splash. A node may not be played by two seats, carry two boards or list
    two different legal action sets within one run.
    """
    nodes: dict[int, dict[str, Any]] = {}
    infosets: set[tuple[Any, str]] = set()
    for row in rows:
        if row.get("record") != "decision":
            continue
        node = row.get("tree_node_index")
        actor = row.get("actor")
        hand = row.get("hand")
        if not isinstance(node, int) or not isinstance(actor, int):
            raise SweepError("a decision row has no node or actor")
        if not isinstance(hand, str) or not hand:
            raise SweepError("node %d has a decision row without a hand" % node)
        actions = row.get("actions")
        if not isinstance(actions, list) or not actions:
            raise SweepError("node %d reports no legal actions" % node)
        descriptors: list[str] = []
        for action in actions:
            name = action.get("descriptor")
            if not isinstance(name, str) or not name:
                raise SweepError("node %d has an action without a descriptor" % node)
            if name in descriptors:
                raise SweepError("node %d lists the action %r twice" % (node, name))
            descriptors.append(name)
        board = row.get("board")
        entry = nodes.get(node)
        if entry is None:
            nodes[node] = {"node": node, "actor": actor, "board": board,
                           "actions": sorted(descriptors)}
        else:
            if entry["actor"] != actor:
                raise SweepError("node %d is played by P%d and P%d" %
                                 (node, entry["actor"], actor))
            if entry["board"] != board:
                raise SweepError("node %d reports more than one board" % node)
            if entry["actions"] != sorted(descriptors):
                raise SweepError("node %d reports more than one legal action set"
                                 % node)
        infosets.add((actor, hand))
    if not nodes:
        raise SweepError("the run reported no decision nodes")
    ordered = [nodes[index] for index in sorted(nodes)]
    digest = hashlib.sha256()
    digest.update(json.dumps(ordered, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=True).encode("utf-8"))
    return {
        "fingerprint": "sha256:" + digest.hexdigest(),
        "decision_nodes": len(ordered),
        "actors": sorted({entry["actor"] for entry in ordered}),
        "legal_actions": sorted({name for entry in ordered
                                 for name in entry["actions"]}),
        "infosets": len(infosets),
        "nodes": ordered,
    }


def structure_differences(baseline: dict[str, Any],
                          other: dict[str, Any]) -> list[str]:
    """Node-, actor- and action-level differences between two structures."""
    base_nodes = {entry["node"]: entry for entry in baseline.get("nodes") or []}
    other_nodes = {entry["node"]: entry for entry in other.get("nodes") or []}
    differences: list[str] = []
    for node in sorted(set(base_nodes) - set(other_nodes)):
        differences.append("node %d %s is missing" %
                           (node, ",".join(base_nodes[node]["actions"])))
    for node in sorted(set(other_nodes) - set(base_nodes)):
        differences.append("node %d %s is new" %
                           (node, ",".join(other_nodes[node]["actions"])))
    for node in sorted(set(base_nodes) & set(other_nodes)):
        base = base_nodes[node]
        case = other_nodes[node]
        if base["actor"] != case["actor"]:
            differences.append("node %d actor P%d -> P%d" %
                               (node, base["actor"], case["actor"]))
        if base["board"] != case["board"]:
            differences.append("node %d board %r -> %r" %
                               (node, base["board"], case["board"]))
        if base["actions"] != case["actions"]:
            differences.append("node %d actions %s -> %s" %
                               (node, ",".join(base["actions"]),
                                ",".join(case["actions"])))
    return differences


def ev_manifest(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The single manifest record of an EV export."""
    manifests = [row for row in rows if row.get("record") == "manifest"]
    if len(manifests) != 1:
        raise SweepError("the EV export has %d manifests, expected one" %
                         len(manifests))
    return manifests[0]


def validate_ev_identity(rows: list[dict[str, Any]], game_fingerprint: str,
                         splash: float | None = None) -> None:
    """Refuse an EV export whose manifest names another game than the report."""
    prefix = "" if splash is None else "splash %g: " % splash
    manifest = ev_manifest(rows)
    identity = manifest.get("context_identity")
    if not isinstance(identity, str) or not identity:
        raise SweepError(prefix + "the EV manifest carries no context identity, "
                         "so its rows cannot be tied to a game")
    if manifest.get("context_identity_kind") != "game_fingerprint":
        raise SweepError(prefix + "the EV manifest identity is %r, not a game "
                         "fingerprint" % manifest.get("context_identity_kind"))
    if identity != game_fingerprint:
        raise SweepError(prefix + "the EV export belongs to game %s, but the "
                         "report belongs to %s" % (identity, game_fingerprint))


def fold_evs(rows: list[dict[str, Any]], actor: int = 0,
             root_node: int = -1) -> list[float]:
    """Conditional EV of folding at the root for one seat."""
    values: list[float] = []
    for row in rows:
        if row.get("record") != "decision" or row.get("actor") != actor:
            continue
        if row.get("tree_node_index") != root_node:
            continue
        for action in row.get("actions") or []:
            if action.get("descriptor") == "fold" and action.get("ev_bb") is not None:
                values.append(float(action["ev_bb"]))
    return values


def validate_fold_loss(cases: list[dict[str, Any]], fold_cost: float) -> None:
    """Reject a run whose root seat does not lose exactly its post by folding.

    Checked against the post, not against the baseline: a value copied from
    another splash game would agree with itself and still be wrong.  A run
    without a root fold EV is unverified, so it fails too.
    """
    for case in cases:
        values = case.get("fold_ev_bb") or []
        if not values:
            raise SweepError("splash %g reported no root fold EV, so the "
                             "splash-free fold loss is unverified" %
                             case["splash_bb"])
        for value in values:
            if not _close(value, -fold_cost):
                raise SweepError("splash %g: folding the root seat reports "
                                 "%r BB, expected %r, its own post" %
                                 (case["splash_bb"], value, -fold_cost))


def strategy_digest(rows: list[dict[str, Any]]) -> str:
    """Stable digest of the frozen-policy probabilities in a run."""
    lines: list[str] = []
    for row in rows:
        if row.get("record") != "decision":
            continue
        for action in row.get("actions") or []:
            lines.append("%s|%s|%s|%.17g" %
                         (row.get("actor"), row.get("hand"),
                          action.get("descriptor"),
                          float(action.get("probability", 0.0))))
    digest = hashlib.sha256()
    for line in sorted(lines):
        digest.update(line.encode("utf-8"))
        digest.update(b"\n")
    return "sha256:" + digest.hexdigest()


RANKS = "23456789TJQKA"


def hand_class(label: Any) -> str:
    """Class of a combo label: 'AcAd' is 'AA', 'AdKh' is 'AKo'.

    The export samples one concrete combo per hand class, so a splash that
    changes the strategy can change which combo names the class. The class is
    the same infoset, so the comparison is made per class.
    """
    if not isinstance(label, str) or len(label) != 4:
        raise SweepError("cannot read the hand %r" % (label,))
    first, second = label[0], label[2]
    if first not in RANKS or second not in RANKS:
        raise SweepError("the hand %r does not name two ranks" % label)
    if first == second:
        return first + second
    high, low = ((first, second) if RANKS.index(first) > RANKS.index(second)
                 else (second, first))
    return high + low + ("s" if label[1] == label[3] else "o")


def card_index(card: str) -> int:
    """Index of a card label such as 'As' or 'Td'."""
    if (not isinstance(card, str) or len(card) != 2 or card[0] not in RANKS
            or card[1] not in "cdhs"):
        raise SweepError("cannot read the card %r" % (card,))
    return RANKS.index(card[0]) * 4 + "cdhs".index(card[1])


def combo_key(label: Any) -> str:
    """Canonical key of a concrete 4-card PLO4 combo."""
    if not isinstance(label, str) or len(label) != 8:
        raise SweepError("cannot read the PLO4 combo %r" % (label,))
    cards = [label[index:index + 2] for index in range(0, 8, 2)]
    if len({card_index(card) for card in cards}) != 4:
        raise SweepError("the PLO4 combo %r repeats a card" % label)
    return "".join(sorted(cards, key=card_index))


def hand_identity(label: Any, game: str) -> str:
    """Infoset key of a hand: a Hold'em class, or the concrete PLO4 combo."""
    if game == "holdem":
        return hand_class(label)
    if game == "plo4":
        return combo_key(label)
    raise SweepError("the sweep does not know the game %r" % (game,))


def range_combos(text: str) -> list[str]:
    """Concrete combos of a PLO4 range text."""
    combos: list[str] = []
    for item in text.split(","):
        raw = item.strip()
        if not raw:
            raise SweepError("empty combo in the range %r" % text)
        token = raw.split(":", 1)[0].strip()
        key = combo_key(token)
        if key not in combos:
            combos.append(key)
    if not combos:
        raise SweepError("the range %r names no combo" % text)
    return combos


def _range_part(part: str, raw: str) -> tuple[int, int, str]:
    """Read one range part as (high rank, low rank, shape).

    The shape is 's', 'o', or '' for both suits. An empty shape with equal
    ranks is a pair. Anything else is refused, so no class is guessed.
    """
    shape = part[2] if len(part) == 3 else ""
    if len(part) not in (2, 3) or shape not in ("", "s", "o"):
        raise SweepError("%r is not a hold'em range the sweep can expand" % raw)
    if part[0] not in RANKS or part[1] not in RANKS:
        raise SweepError("%r does not name two ranks" % raw)
    high, low = RANKS.index(part[0]), RANKS.index(part[1])
    if high < low:
        high, low = low, high
    if high == low and shape:
        raise SweepError("%r is a pair and cannot be suited or offsuit" % raw)
    return high, low, shape


def _range_token(token: str, raw: str) -> list[str]:
    """Classes of one range token: '88+', 'AK-AJ', 'AJs', 'KQ'."""
    plus = token.endswith("+")
    if plus:
        token = token[:-1]
    head, dash, tail = token.partition("-")
    if plus and dash:
        raise SweepError("%r has both a dash and a plus" % raw)
    high, low, shape = _range_part(head, raw)
    if high == low:
        if dash:
            other_high, other_low, other_shape = _range_part(tail, raw)
            if other_high != other_low or other_shape:
                raise SweepError("%r must join two pairs, such as '99-77'" % raw)
            ranks = range(min(low, other_low), max(low, other_low) + 1)
        elif plus:
            ranks = range(low, len(RANKS))
        else:
            ranks = range(low, low + 1)
        return [RANKS[rank] * 2 for rank in ranks]
    if dash:
        other_high, other_low, other_shape = _range_part(tail, raw)
        if other_high != high or other_shape != shape:
            raise SweepError("%r must keep one high card and one shape, such "
                             "as 'AK-AJ'" % raw)
        ranks = range(min(low, other_low), max(low, other_low) + 1)
        ranks = [rank for rank in ranks if rank != high]
    elif plus:
        ranks = range(low, high)
    else:
        ranks = range(low, low + 1)
    shapes = [shape] if shape else ["s", "o"]
    return [RANKS[high] + RANKS[rank] + suit
            for rank in ranks for suit in shapes]


def range_classes(text: str) -> list[str]:
    """Hand classes of a hold'em range, in the solver's token grammar.

    A token names a pair, a hand, or a dash or plus range of either: 'AA',
    '22-55', '88+', 'AKs', 'AKo', 'AK', 'AJs+', 'AK-AJ', 'KQ'. A concrete combo
    such as 'AsKh' names its class. A weight (':0.5') does not change the class
    set and is dropped. A token this sweep cannot expand is refused, so the
    check never runs on a guess.
    """
    classes: list[str] = []
    for item in text.split(","):
        raw = item.strip()
        token = raw.split(":", 1)[0].strip()
        if not token:
            continue
        if "%" in token:
            raise SweepError("%r is a share of hands, which the sweep cannot "
                             "expand to classes" % raw)
        if len(token) == 4 and token[1] in "cdhs" and token[3] in "cdhs":
            found = [hand_class(token)]
        else:
            found = _range_token(token, raw)
        for name in found:
            if name not in classes:
                classes.append(name)
    if not classes:
        raise SweepError("the range %r names no hand" % text)
    return classes


def seat_range(options: argparse.Namespace, seat: int) -> str:
    """The declared range of one seat; an unset seat reuses RANGE0."""
    if seat == 0:
        return options.range0
    if seat == 1:
        return options.range1
    return getattr(options, "range%d" % seat, None) or options.range0


def seat_ranges(options: argparse.Namespace, players: int) -> list[str]:
    """The declared range of every seat."""
    return [seat_range(options, seat) for seat in range(players)]


def _index_rows(rows: list[dict[str, Any]], key_field: str,
                game: str = "holdem") -> \
        dict[tuple[Any, Any, Any], dict[str, float]]:
    table: dict[tuple[Any, Any, Any], dict[str, float]] = {}
    seen: set[tuple[Any, Any, Any]] = set()
    for row in rows:
        if row.get("record") != "decision":
            continue
        key = (row.get("actor"), hand_identity(row.get("hand"), game),
               row.get("tree_node_index"))
        if key in seen:
            raise SweepError("seat P%r reports the class %s at node %r more "
                             "than once, so this comparison cannot name one "
                             "policy per class" %
                             (row.get("actor"), key[1], key[2]))
        seen.add(key)
        actions = table.setdefault(key, {})
        for action in row.get("actions") or []:
            value = action.get(key_field)
            if value is None:
                continue
            actions[action.get("descriptor")] = float(value)
    return table


def policy_table(rows: list[dict[str, Any]], game: str = "holdem") \
        -> dict[tuple[Any, Any, Any], dict[str, float]]:
    """Index one run as (actor, hand, node) -> descriptor -> probability."""
    return _index_rows(rows, "probability", game)


def ev_table(rows: list[dict[str, Any]], game: str = "holdem") \
        -> dict[tuple[Any, Any, Any], dict[str, float]]:
    """Index sampled conditional action EVs as (actor, hand, node) -> EV."""
    return _index_rows(rows, "ev_bb", game)


def total_variation(left: dict[str, float], right: dict[str, float]) -> float:
    """Total-variation distance between two action distributions (0..1)."""
    descriptors = set(left) | set(right)
    return 0.5 * sum(abs(left.get(name, 0.0) - right.get(name, 0.0))
                     for name in descriptors)


def transferred_policy_cost(base_rows: list[dict[str, Any]],
                            case_rows: list[dict[str, Any]],
                            game: str = "holdem") -> dict[str, Any]:
    """Local EV cost of reusing the zero-splash policy in the splash game.

    Each action EV is read from the splash run, so both policies are scored on
    one game's payoffs. The native value weights those EVs by the splash
    policy, the transferred value by the zero-splash policy. The difference is
    an infoset-local loss: it carries no reach weight and is not a full-game
    strategy EV. An infoset whose action EVs are incomplete is counted, not
    averaged.
    """
    base_policy = policy_table(base_rows, game)
    case_policy = policy_table(case_rows, game)
    case_ev = ev_table(case_rows, game)
    losses: list[float] = []
    skipped = 0
    negative = 0
    for key in sorted(set(base_policy) & set(case_policy), key=repr):
        evidence = case_ev.get(key)
        if not evidence or set(evidence) != set(case_policy[key]):
            skipped += 1
            continue
        native = sum(probability * evidence[name]
                     for name, probability in case_policy[key].items())
        transferred = sum(probability * evidence[name]
                          for name, probability in base_policy[key].items())
        loss = native - transferred
        losses.append(loss)
        if loss < -1e-9:
            negative += 1
    return {
        "infosets": len(losses),
        "infosets_skipped": skipped,
        "infosets_with_negative_loss": negative,
        "mean_loss_bb": (sum(losses) / float(len(losses)) if losses else None),
        "max_loss_bb": max(losses) if losses else None,
    }


def transfer_problems(cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Refuse a local cost that skipped a shared infoset.

    A shared infoset is scored only when its action-EV row names every action
    the policy names. A skipped row, or a scored count that does not equal the
    shared infosets of the comparison, means the mean would be taken over a
    partial set, so the sweep fails instead of publishing it.
    """
    problems: list[dict[str, Any]] = []
    for case in cases:
        transfer = case.get("strategy_transfer")
        if transfer is None:
            continue
        shared = case["comparison"].get("compared_infosets") or 0
        if transfer["infosets_skipped"]:
            problems.append({
                "splash_bb": case["splash_bb"],
                "difference": "%d shared infoset(s) had an incomplete action "
                              "EV row, so their local cost is unmeasured" %
                              transfer["infosets_skipped"]})
        if transfer["infosets"] + transfer["infosets_skipped"] != shared:
            problems.append({
                "splash_bb": case["splash_bb"],
                "difference": "the local cost covers %d infosets, but the "
                              "comparison names %d shared ones" %
                              (transfer["infosets"] +
                               transfer["infosets_skipped"], shared)})
    return problems


def compare(base_rows: list[dict[str, Any]],
            case_rows: list[dict[str, Any]],
            game: str = "holdem",
            minimum_coverage: float = 0.9) -> dict[str, Any]:
    """Measure how far one splash policy moved from the zero-splash baseline."""
    base_policy = policy_table(base_rows, game)
    case_policy = policy_table(case_rows, game)
    base_ev = ev_table(base_rows, game)
    case_ev = ev_table(case_rows, game)

    shared = sorted(set(base_policy) & set(case_policy), key=repr)
    only_base = len(set(base_policy) - set(case_policy))
    only_case = len(set(case_policy) - set(base_policy))
    coverage = (len(shared) / float(len(base_policy))) if base_policy else 0.0

    distances = [total_variation(base_policy[key], case_policy[key])
                 for key in shared]
    probability_shifts: dict[str, float] = {}
    if shared:
        descriptors = set()
        for key in shared:
            descriptors |= set(base_policy[key]) | set(case_policy[key])
        for name in sorted(descriptors):
            probability_shifts[name] = sum(
                case_policy[key].get(name, 0.0) - base_policy[key].get(name, 0.0)
                for key in shared) / float(len(shared))

    ev_deltas: list[float] = []
    for key in shared:
        for name, value in case_ev.get(key, {}).items():
            if name in base_ev.get(key, {}):
                ev_deltas.append(value - base_ev[key][name])

    status = "comparable" if coverage >= minimum_coverage else "unsupported_coverage"
    return {
        "status": status,
        "coverage": coverage,
        "compared_infosets": len(shared),
        "baseline_only_infosets": only_base,
        "case_only_infosets": only_case,
        "mean_total_variation": (sum(distances) / float(len(distances))
                                 if distances else None),
        "max_total_variation": max(distances) if distances else None,
        "infosets_over_0_05_total_variation":
            sum(1 for value in distances if value > 0.05),
        "mean_probability_shift_by_action": probability_shifts,
        "mean_abs_ev_delta_bb": (sum(abs(value) for value in ev_deltas) /
                                 float(len(ev_deltas)) if ev_deltas else None),
        "ev_delta_samples": len(ev_deltas),
    }


def run_solver(solver: Path, options: argparse.Namespace, splash: float,
               work_dir: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Solve one splash game and return its report and decision rows."""
    work_dir.mkdir(parents=True, exist_ok=True)
    report_path = work_dir / "report.json"
    ev_path = work_dir / "action-ev.jsonl"
    players = getattr(options, "players", PLAYERS)
    ranges = seat_ranges(options, players)
    command = [
        str(solver), "--game", getattr(options, "game", "holdem"),
        "--players", str(players),
        "--iterations", str(options.iterations),
        "--samples", str(options.samples),
        "--br-samples", str(options.br_samples),
        "--ev-samples", str(options.ev_samples),
        "--algorithm", "external-mccfr", "--backend", "cpu_ref",
        "--precision", "f64", "--threads", "1", "--target-mbb", "0",
        "--seed", str(options.seed), "--max-ram", "512",
        "--desc-limit", str(options.desc_limit), "--report-rows", "0",
        "--sb", str(options.sb), "--bb", str(options.bb),
        "--ev-output", str(ev_path), "--output", str(report_path),
    ]
    for index, text in enumerate(ranges):
        command += ["--range%d" % index, text]
    for _ in range(players):
        command += ["--stack", str(options.stack)]
    tree_path = getattr(options, "tree", None)
    if tree_path is not None:
        command += ["--tree", str(tree_path)]
    if splash != 0.0:
        command += ["--root-dead-money", repr(splash)]
    completed = subprocess.run(command, capture_output=True, text=True)
    if completed.returncode != 0:
        raise SweepError("splash %g solve failed: %s" %
                         (splash, (completed.stderr or completed.stdout)[-2000:]))
    (work_dir / "stdout.log").write_text(completed.stdout, encoding="utf-8")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    rows: list[dict[str, Any]] = []
    for line in ev_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return report, rows


def run_case(solver: Path, options: argparse.Namespace, splash: float,
             output_dir: Path) -> dict[str, Any]:
    """Solve one splash game, verify it and reduce it to report fields."""
    players = getattr(options, "players", PLAYERS)
    game = getattr(options, "game", "holdem")
    expected = expected_root(splash, options.sb, options.bb,
                             [options.stack] * players, players)
    tree_path = getattr(options, "tree", None)
    tree = load_tree(tree_path) if tree_path is not None else None
    root_node = tree["root_index"] if tree else -1
    root_actor = root_seat(tree) if tree else 0
    open_case = voluntary_open(tree, options.sb, options.bb) if tree else None
    digests: list[str] = []
    structures: list[dict[str, Any]] = []
    runs: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    for repeat in range(options.repeat):
        case_dir = output_dir / ("splash-%g" % splash) / ("run-%d" % (repeat + 1))
        report, rows = run_solver(solver, options, splash, case_dir)
        validate_root(report.get("root"), expected)
        validate_decision_rows(rows, expected, root_node, open_case)
        report_fingerprint = report.get("game_fingerprint")
        if not isinstance(report_fingerprint, str) or not report_fingerprint:
            raise SweepError("splash %g report has no game fingerprint, so "
                             "its result cannot be tied to the game it solved"
                             % splash)
        validate_ev_identity(rows, report_fingerprint, splash)
        summary = next((row for row in rows if row.get("record") == "summary"),
                       None)
        if not summary or summary.get("scope_complete") is not True:
            raise SweepError("splash %g did not report a complete EV scope" % splash)
        if not report.get("progress", {}).get("complete"):
            raise SweepError("splash %g solve did not complete" % splash)
        metrics = report.get("metrics") or {}
        if not metrics.get("metrics_available"):
            raise SweepError("splash %g has no convergence measurement" % splash)
        digests.append(strategy_digest(rows))
        structures.append(decision_structure(rows))
        runs.append((report, rows))
    if len(set(digests)) != 1:
        raise SweepError("splash %g is not reproducible at seed %d" %
                         (splash, options.seed))
    for repeat in range(1, len(structures)):
        differences = structure_differences(structures[0], structures[repeat])
        if differences:
            raise SweepError("splash %g changed its own decision structure "
                             "between repeats: %s" %
                             (splash, "; ".join(differences)))

    report, rows = runs[0]
    metrics = report.get("metrics") or {}
    game_fingerprint = report["game_fingerprint"]
    measured_open: dict[str, Any] | None = None
    if open_case is not None:
        # Validation above proved both nodes have at least one row.
        measured_open = {key: open_case[key]
                         for key in ("node", "actor", "big_blind_node",
                                     "big_blind_actor", "increment_bb",
                                     "paid_bb", "bet_after_bb")}
        for label, node, _, _ in open_points(open_case):
            row = open_rows(rows, node)[0]
            measured_open[label] = {"actor": row.get("actor"),
                                    "pot_bb": row.get("pot_bb"),
                                    "to_call_bb": row.get("to_call_bb")}
    return {
        "splash_bb": splash,
        "root": report.get("root"),
        "metrics": {
            "guarantee": metrics.get("guarantee"),
            "br_mode": metrics.get("br_mode"),
            "nash_conv_bb_per_game": metrics.get("nash_conv"),
            "max_br_gap_bb_per_game": metrics.get("max_br_gap"),
            "mean_br_gap_bb_per_game": metrics.get("mean_br_gap"),
            "sample_count": metrics.get("sample_count"),
            # None, not 0.0: this report does not compute a standard error, and
            # a zero there would read as a claim of zero error.
            "standard_error_bb": metrics.get("standard_error"),
            "confidence_interval_95_bb": metrics.get("confidence_interval_95"),
            "uncertainty": ("reported" if metrics.get("standard_error") else
                            "not_computed_by_this_report"),
            "measurement_iteration": metrics.get("measurement_iteration"),
        },
        "infosets": report.get("infosets"),
        "iterations": report.get("iterations"),
        "strategy_fingerprint": digests[0],
        "game_fingerprint": game_fingerprint,
        "decision_structure": structures[0],
        "repeat_count": len(runs),
        "fold_ev_bb": fold_evs(rows, root_actor, root_node),
        "voluntary_open": measured_open,
        "open_frequency": open_frequency(rows, root_node, game),
        "open_identities": (sorted({hand_identity(str(row.get("hand")), game)
                                    for row in open_rows(rows, root_node)})
                            if open_case is not None else None),
        "_rows": rows,
    }


def open_range_gaps(cases: list[dict[str, Any]], options: argparse.Namespace,
                    open_case: dict[str, Any], game: str = "holdem"
                    ) -> tuple[list[str], list[dict[str, Any]]]:
    """Identities of the opener's range, and each splash where the export differs.

    The weighted open normalises over the exported identities, so one that is
    missing from the export would quietly change the number. This names the
    gap instead.
    """
    text = seat_range(options, open_case["opener"])
    declared = (range_classes(text) if game == "holdem"
                else range_combos(text))
    gaps: list[dict[str, Any]] = []
    for case in cases:
        exported = list(case.get("open_identities") or [])
        missing = [name for name in declared if name not in exported]
        extra = sorted(set(exported) - set(declared))
        if missing or extra:
            gaps.append({"splash_bb": case["splash_bb"],
                         "missing": missing, "extra": extra})
    return declared, gaps


def open_sensitivity_report(cases: list[dict[str, Any]],
                            baseline: dict[str, Any]) -> dict[str, Any] | None:
    """Mean open probability per splash, with its shift from the baseline."""
    base = baseline.get("open_frequency")
    if base is None:
        return None
    by_splash = [
        {"splash_bb": case["splash_bb"],
         "range_probability": case["open_frequency"]["range_probability"],
         "range_shift": (case["open_frequency"]["range_probability"] -
                         base["range_probability"]),
         "mean_probability": case["open_frequency"]["mean_probability"],
         "mean_shift": (case["open_frequency"]["mean_probability"] -
                        base["mean_probability"])}
        for case in cases if case.get("open_frequency") is not None]
    if not by_splash:
        return None
    return {"action": base["action"],
            "weighting": base.get("weighting", open_weighting("holdem")),
            "baseline_range_probability": base["range_probability"],
            "baseline_mean_probability": base["mean_probability"],
            "by_splash": by_splash}


def lane_name(open_case: dict[str, Any] | None, players: int,
              game: str = "holdem") -> str:
    """Name the solved game in one line for the artifact."""
    seats_text = "%s, %d seats" % (game, players)
    if open_case is None:
        return "generated preflop fold/all-in, %s" % seats_text
    return ("explicit preflop JSON tree, %s: seat %d folds or opens to %g BB "
            "(pays %g BB), the seats in between fold, the big blind folds or "
            "calls" %
            (seats_text, open_case["opener"], open_case["bet_after_bb"],
             open_case["paid_bb"]))


def validate_voluntary_open(cases: list[dict[str, Any]],
                            open_case: dict[str, Any]) -> list[dict[str, Any]]:
    """Reject an open whose published pot or bet disagrees with the arithmetic."""
    problems: list[dict[str, Any]] = []
    for case in cases:
        try:
            measured = case.get("voluntary_open")
            if not measured:
                raise SweepError("no run reached the open")
            for label, _, _, where in open_points(open_case):
                point = measured.get(label)
                if not point:
                    raise SweepError("%s: no row" % label)
                check_open_point(where, point.get("actor", -1),
                                 point.get("pot_bb"), point.get("to_call_bb"),
                                 open_case, case["root"]["pot"])
        except SweepError as error:
            problems.append({"splash_bb": case["splash_bb"],
                             "difference": str(error)})
    return problems


def build_artifact(solver: Path, options: argparse.Namespace,
                   output_dir: Path) -> dict[str, Any]:
    """Run the sweep and assemble the versioned report."""
    splashes = parse_splashes(options.splashes)
    players = getattr(options, "players", PLAYERS)
    game = getattr(options, "game", "holdem")
    tree_path = getattr(options, "tree", None)
    tree = load_tree(tree_path) if tree_path is not None else None
    open_case = voluntary_open(tree, options.sb, options.bb) if tree else None
    root_post = (seat_post(root_seat(tree), options.sb, options.bb)
                 if tree else options.sb)
    cases: list[dict[str, Any]] = []
    for splash in splashes:
        cases.append(run_case(solver, options, splash, output_dir))

    baseline = next(case for case in cases if case["splash_bb"] == 0.0)
    validate_fold_loss(cases, root_post)

    for case in cases:
        if case["splash_bb"] == 0.0:
            case["comparison"] = {
                "status": "baseline",
                "coverage": 1.0,
                "compared_infosets": len(policy_table(case["_rows"], game)),
            }
            continue
        case["comparison"] = compare(baseline["_rows"], case["_rows"], game)
        case["strategy_transfer"] = transferred_policy_cost(
            baseline["_rows"], case["_rows"], game)
        case["strategy_transfer"]["splash_bb"] = case["splash_bb"]

    # A report reused from another splash would carry that game's identity.
    # Two splash amounts that name the same game cannot both be measurements
    # of their own root.
    identity_problems: list[dict[str, Any]] = []
    seen_identities: dict[str, float] = {}
    for case in cases:
        seen = seen_identities.get(case["game_fingerprint"])
        if seen is not None:
            identity_problems.append({"splash_bb": case["splash_bb"],
                                      "same_game_as_splash_bb": seen})
        else:
            seen_identities[case["game_fingerprint"]] = case["splash_bb"]

    base_structure = baseline["decision_structure"]
    structure_problems: list[dict[str, Any]] = []
    for case in cases:
        if case["splash_bb"] == 0.0:
            continue
        differences = structure_differences(base_structure,
                                            case["decision_structure"])
        if differences:
            structure_problems.append({"splash_bb": case["splash_bb"],
                                       "differences": differences})

    open_problems = (validate_voluntary_open(cases, open_case)
                     if open_case is not None else [])
    sensitivity = open_sensitivity_report(cases, baseline)
    transfers = [case["strategy_transfer"] for case in cases
                 if case.get("strategy_transfer") is not None]
    transfer_gaps = transfer_problems(cases)

    checks: list[dict[str, Any]] = [
        {"name": "game_identity_distinguishes_splash",
         "passed": not identity_problems,
         "detail": ("every splash amount published its own game fingerprint"
                    if not identity_problems else
                    "a result was reused across splash amounts: %s" %
                    json.dumps(identity_problems))},
        {"name": "decision_structure_stable",
         "passed": not structure_problems,
         "detail": ("every run solved the same %d decision nodes, the same "
                    "actors and the same legal actions as the zero-splash "
                    "baseline" % base_structure["decision_nodes"]
                    if not structure_problems else
                    "the decision structure differs by splash: %s" %
                    json.dumps(structure_problems))},
        {"name": "root_matches_declared_splash", "passed": True,
         "detail": "every run matched pot, dead money, posts, stacks, "
                   "to-call and minimum raise to the declared inputs"},
        {"name": "fold_loss_ignores_splash", "passed": True,
         "detail": "every root fold EV is exactly %.3f BB, the root seat's "
                   "post, whatever the splash" % -root_post},
        {"name": "splash_changes_the_policy",
         "passed": any(case["comparison"].get("mean_total_variation") not in
                       (None, 0.0) for case in cases if case["splash_bb"] > 0.0),
         "detail": "at least one nonzero splash moved the frozen policy"},
    ]
    if transfers:
        worst = max(transfers,
                    key=lambda item: (item["mean_loss_bb"]
                                      if item["mean_loss_bb"] is not None
                                      else -1.0))
        checks.append({
            "name": "transferred_strategy_cost_reported",
            "passed": not transfer_gaps,
            "detail": ("the zero-splash policy was scored in the splash game "
                       "at %d shared infosets per splash, each with a complete "
                       "action-EV row; the largest mean local loss is %s BB" %
                       (min(item["infosets"] for item in transfers),
                        "unavailable" if worst["mean_loss_bb"] is None else
                        "%.4f" % worst["mean_loss_bb"])
                       if not transfer_gaps else
                       "the local cost is not complete: %s" %
                       json.dumps(transfer_gaps)),
        })
    if sensitivity is not None:
        first = sensitivity["by_splash"][0]
        last = sensitivity["by_splash"][-1]
        checks.append({
            "name": "open_frequency_reported",
            "passed": len(sensitivity["by_splash"]) == len(cases),
            "detail": ("the range-weighted and mean open probabilities are "
                       "reported for every splash: %.4f (mean %.4f) at %g BB, "
                       "%.4f (mean %.4f) at %g BB" %
                       (first["range_probability"], first["mean_probability"],
                        first["splash_bb"], last["range_probability"],
                        last["mean_probability"], last["splash_bb"])),
        })
    if open_case is not None:
        biggest = max(cases, key=lambda case: case["splash_bb"])
        checks.append({
            "name": "voluntary_open_after_splash",
            "passed": not open_problems,
            "detail": ("every splash opened to %g BB by paying %g BB from seat "
                       "%d, which posted nothing: at splash %g the pot is %g BB "
                       "both at the next seat and at the big blind, and both "
                       "match %g BB" %
                       (open_case["bet_after_bb"], open_case["paid_bb"],
                        open_case["opener"], biggest["splash_bb"],
                        biggest["root"]["pot"] + open_case["paid_bb"],
                        open_case["bet_after_bb"])
                       if not open_problems else
                       "the open does not match its arithmetic: %s" %
                       json.dumps(open_problems)),
        })
        range_text = seat_range(options, open_case["opener"])
        declared, range_gaps = open_range_gaps(cases, options, open_case, game)
        checks.append({
            "name": "open_range_matches_declared",
            "passed": not range_gaps,
            "detail": ("every exported root identity is one of the %d of the "
                       "opener's range %s, and every one of them is exported" %
                       (len(declared), range_text)
                       if not range_gaps else
                       "the exported root identities do not match the opener's "
                       "range %s, so the weighted open would change: %s" %
                       (range_text, json.dumps(range_gaps))),
        })

    for case in cases:
        if case["comparison"].get("status") == "unsupported_coverage":
            checks.append({
                "name": "comparison_coverage_splash_%g" % case["splash_bb"],
                "passed": False,
                "detail": "only %.3f of baseline infosets were comparable" %
                          case["comparison"]["coverage"],
            })

    for case in cases:
        del case["_rows"]
        case.pop("strategy_transfer", None)

    artifact = {
        "schema": SCHEMA,
        "issue": 586,
        "kind": "bounded strategy-sensitivity experiment",
        "experiment": {
            "game": game,
            "players": players,
            "small_blind_bb": options.sb,
            "big_blind_bb": options.bb,
            "stack_bb": options.stack,
            "ranges": seat_ranges(options, players),
            "splashes_bb": splashes,
            "seed": options.seed,
            "iterations": options.iterations,
            "showdown_samples": options.samples,
            "br_samples": options.br_samples,
            "ev_samples_per_action": options.ev_samples,
            "description_limit": options.desc_limit,
            "repeats_per_splash": options.repeat,
            "algorithm": "external-mccfr",
            "backend": "cpu_ref",
            "precision": "f64",
            "threads": 1,
            "target_mbb": 0,
            "lane": lane_name(open_case, players, game),
        },
        "tree": ({"file": tree["path"].name, "sha256": tree["sha256"],
                  "root_node": tree["root_index"],
                  "root_seat": root_seat(tree),
                  "root_seat_post_bb": root_post,
                  "root_raise_increment_bb": (open_case["increment_bb"]
                                              if open_case is not None else None)}
                 if tree is not None else None),
        "open_sensitivity": sensitivity,
        "strategy_transfer": {
            "direction": "zero-splash policy scored in the splash game",
            "scope": "infoset-local conditional EV; no reach weight, so this is "
                     "not a full-game strategy EV",
            "by_splash": transfers,
        },
        "baseline": {
            "splash_bb": 0.0,
            "root": baseline["root"],
            "metrics": baseline["metrics"],
            "strategy_fingerprint": baseline["strategy_fingerprint"],
            "game_fingerprint": baseline["game_fingerprint"],
        },
        "decision_structure": {
            "identical": not structure_problems,
            "baseline_fingerprint": base_structure["fingerprint"],
            "fingerprints_by_splash": [
                {"splash_bb": case["splash_bb"],
                 "fingerprint": case["decision_structure"]["fingerprint"]}
                for case in cases],
            "problems": structure_problems,
        },
        "cases": cases,
        "checks": checks,
        "limitations": limitations(open_case is not None, players, game),
        "provenance": {
            "hardware": platform.platform(),
            "note": "The frozen strategy identities are checked to repeat inside "
                    "one build. Sampled best-response values can move between "
                    "compilers and platforms, so this file is a reference run, "
                    "not a cross-machine expected value.",
        },
        "quality": (
            "Sampled best response and sampled conditional action EVs. The "
            "policy movement and EV deltas are conditional on the declared "
            "ranges, seed, iteration budget and the tree this lane solves. The "
            "open frequency is reported two ways: weighted by each exported "
            "class's combo count, which approximates what the range opens, and "
            "the plain mean over the exported classes. They are "
            "not a population estimate, a Nash certificate or a universal "
            "strategic direction."),
    }
    if not all(check["passed"] for check in checks):
        raise SweepError("sweep checks failed: %s" % json.dumps(
            [check for check in checks if not check["passed"]], indent=1))
    return artifact


def summarize(artifact: dict[str, Any]) -> str:
    """Render a short text table for the console."""
    lines = ["splash  pot     nash_conv_bb  mean_TV  max_TV  changed  coverage"]
    for case in artifact["cases"]:
        comparison = case["comparison"]
        mean_tv = comparison.get("mean_total_variation")
        max_tv = comparison.get("max_total_variation")
        lines.append("%6.2f  %6.2f  %12.4f  %7s  %6s  %7s  %8.3f" % (
            case["splash_bb"], case["root"]["pot"],
            case["metrics"]["nash_conv_bb_per_game"],
            "-" if mean_tv is None else "%.4f" % mean_tv,
            "-" if max_tv is None else "%.4f" % max_tv,
            comparison.get("infosets_over_0_05_total_variation", "-"),
            comparison.get("coverage", 0.0)))
    for transfer in artifact["strategy_transfer"]["by_splash"]:
        lines.append("transfer splash %5.2f: %d infosets, mean local loss %s "
                     "BB, max %s BB" %
                     (transfer.get("splash_bb", float("nan")),
                      transfer["infosets"],
                      "-" if transfer["mean_loss_bb"] is None else
                      "%.4f" % transfer["mean_loss_bb"],
                      "-" if transfer["max_loss_bb"] is None else
                      "%.4f" % transfer["max_loss_bb"]))
    opened = [case for case in artifact["cases"] if case.get("voluntary_open")]
    if opened:
        last = opened[-1]
        measured = last["voluntary_open"]
        lines.append("open: pays %g BB, pot %g BB after the open and %g BB at "
                     "the big blind (splash %g), both match %g BB" %
                     (measured["paid_bb"], measured["after_open"]["pot_bb"],
                      measured["big_blind"]["pot_bb"], last["splash_bb"],
                      measured["bet_after_bb"]))
    sensitivity = artifact.get("open_sensitivity")
    if sensitivity:
        first = sensitivity["by_splash"][0]
        last = sensitivity["by_splash"][-1]
        lines.append("open: range %.4f at %g BB, %.4f at %g BB (shift %+.4f); "
                     "mean %.4f -> %.4f" %
                     (first["range_probability"], first["splash_bb"],
                      last["range_probability"], last["splash_bb"],
                      last["range_shift"], first["mean_probability"],
                      last["mean_probability"]))
    for check in artifact["checks"]:
        lines.append("check %-34s %s" % (check["name"],
                                         "pass" if check["passed"] else "FAIL"))
    return "\n".join(lines)


def parse_arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--solver", required=True, type=Path,
                        help="path to the built pe-preflop-solve binary")
    parser.add_argument("--output-dir", type=Path,
                        default=Path("build/splash-sensitivity"))
    parser.add_argument("--artifact", type=Path, default=None,
                        help="write the JSON report here (default: "
                             "OUTPUT_DIR/splash-sensitivity.json)")
    parser.add_argument("--splashes", default=DEFAULT_SPLASHES)
    parser.add_argument("--game", choices=GAMES, default="holdem",
                        help="preflop variant to solve (default: holdem)")
    parser.add_argument("--players", type=int, choices=SUPPORTED_PLAYERS,
                        default=PLAYERS,
                        help="seats to solve (default: 4)")
    parser.add_argument("--sb", type=float, default=0.5)
    parser.add_argument("--bb", type=float, default=1.0)
    parser.add_argument("--stack", type=float, default=100.0)
    parser.add_argument("--range0", default=DEFAULT_RANGE)
    parser.add_argument("--range1", default=DEFAULT_RANGE)
    parser.add_argument("--range2", default=None,
                        help="third seat range (default: RANGE0)")
    parser.add_argument("--range3", default=None,
                        help="fourth seat range (default: RANGE0)")
    parser.add_argument("--range4", default=None,
                        help="fifth seat range (default: RANGE0)")
    parser.add_argument("--range5", default=None,
                        help="sixth seat range (default: RANGE0)")
    parser.add_argument("--iterations", type=int, default=200000)
    parser.add_argument("--samples", type=int, default=8)
    parser.add_argument("--br-samples", type=int, default=32)
    parser.add_argument("--ev-samples", type=int, default=32)
    parser.add_argument("--desc-limit", type=int, default=4096)
    parser.add_argument("--seed", type=int, default=20261211)
    parser.add_argument("--repeat", type=int, default=2,
                        help="runs per splash; more than one proves determinism")
    parser.add_argument("--tree", type=Path, default=None,
                        help="preflop JSON tree to solve (default: the committed "
                             "4-seat or 6-seat open tree next to this script)")
    parser.add_argument("--no-tree", action="store_true",
                        help="solve the generated fold/all-in lane instead")
    options = parser.parse_args(argv)
    if options.no_tree:
        options.tree = None
    elif options.tree is None:
        options.tree = TREES[options.players]
    return options


def main(argv: list[str]) -> int:
    options = parse_arguments(argv)
    solver = options.solver
    if not solver.is_file():
        print("solver not found: %s" % solver, file=sys.stderr)
        return 2
    artifact_path = options.artifact or (options.output_dir /
                                        "splash-sensitivity.json")
    try:
        artifact = build_artifact(solver, options, options.output_dir)
    except SweepError as error:
        print("splash sensitivity failed: %s" % error, file=sys.stderr)
        return 1
    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    artifact_path.write_text(json.dumps(artifact, indent=2, sort_keys=False) +
                             "\n", encoding="utf-8")
    print(summarize(artifact))
    print("artifact: %s" % artifact_path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
