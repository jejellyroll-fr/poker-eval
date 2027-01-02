"""Offline selection over an explicitly supplied solver identity snapshot.

The adapter supplies existing infoset, combo, action and bucket identities. It
must enumerate *all* members of each abstract bucket, including non-target
decisions, before asserting complete_buckets. No solver state is written here.
"""
from __future__ import annotations

import ctypes
import hashlib
import math
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from fractions import Fraction
from itertools import permutations

from research.strategic_constraints.analysis_contract import (
    CARD_RANKS,
    CARD_SUITS,
    canonical_digest,
    canonicalize_action_descriptor,
    stable_infoset_key,
)

SCHEMA = "pe-ordered-river-selection/v1"
VERSION = "1"
GAME = "plo4-high-cash-hu"
DECK = tuple(rank + suit for suit in CARD_SUITS for rank in CARD_RANKS)
_CARD_SET = frozenset(DECK)
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}\Z")


@dataclass(frozen=True)
class Action:
    seat: str
    street: str
    id: str
    kind: str
    amount: int | None = None
    pot_before: int | None = None
    to_call: int = 0
    committed: int = 0


@dataclass(frozen=True)
class StackAction(Action):
    """An all-in with the pre-action stack and minimum raise explicitly bound."""

    stack_before: int | None = None
    min_raise_before: int | None = None


@dataclass(frozen=True)
class RoundedAction(Action):
    """A pot fraction rounded down to an explicit integer chip increment."""

    rounding_chip: int | None = None


@dataclass(frozen=True)
class Combo:
    id: str
    cards: tuple[str, ...]
    # Joint reach contribution in the snapshot's declared weight convention.
    weight: float | None = None


@dataclass(frozen=True)
class Decision:
    turn: str
    river: str
    history: tuple[Action, ...]
    actor: str
    infoset: str
    actions: tuple[Action, ...]
    combos: tuple[Combo, ...]
    bucket: str | None = None


@dataclass(frozen=True)
class Snapshot:
    flop: tuple[str, ...]
    decisions: tuple[Decision, ...]
    tree_digest: str
    strategy_digest: str
    generation: int
    baseline_digest: str
    game: str = GAME
    complete_buckets: bool = False
    weight_definition: str | None = None
    projection_bound: bool = False
    unbound_strategy_digest: str | None = None


@dataclass(frozen=True)
class Selection:
    actor: str
    history: tuple[Action, ...]
    tree_digest: str
    strategy_digest: str
    generation: int
    baseline_digest: str
    mode: str = "all"
    runouts: tuple[tuple[str, str], ...] = ()
    textures: tuple[int, ...] = ()
    combo_ids: tuple[str, ...] = ()
    dead: tuple[str, ...] = ()
    known_hands: tuple[tuple[str, ...], ...] = ()
    whole_buckets: bool = False
    # When supplied, identifies the actor's holding within known_hands.
    actor_known_hand: tuple[str, ...] = ()
    # Prefer named acceptance when several abstract buckets collide.
    accepted_buckets: tuple[str, ...] = ()


def load_native_library(path: str):
    """Keep Windows DLL directory handles alive while the library is in use."""
    import os
    from pathlib import Path

    handles = []
    if os.name == "nt":
        directories = [str(Path(path).resolve().parent)]
        directories.extend(filter(None, os.environ.get("POKER_EVAL_DLL_DIRECTORIES", "").split(os.pathsep)))
        root = os.environ.get("POKER_EVAL_DLL_ROOT")
        if root:
            directories.extend(str(parent) for parent in sorted(
                {dll.parent for dll in Path(root).rglob("*.dll")}))
        compiler_bin = os.environ.get("POKER_EVAL_COMPILER_BIN")
        if compiler_bin:
            directories.append(compiler_bin)
        if not compiler_bin and not os.environ.get("POKER_EVAL_DLL_DIRECTORIES") and not root:
            directories.extend(directory for directory in os.environ.get("PATH", "").split(os.pathsep)
                               if directory and Path(directory).is_dir())
        handles = [os.add_dll_directory(directory) for directory in dict.fromkeys(directories)]
    return ctypes.CDLL(path), handles


_native_snapshots = None


def _snapshot_native_library(path):
    """Load a private copy so the loader cannot reuse an older image at the same path."""
    import os
    from pathlib import Path
    import tempfile

    global _native_snapshots
    source = Path(path)
    search_handles = []
    if not source.is_file():
        # Let the platform loader resolve a bare library name first.
        loaded, search_handles = load_native_library(path)
        if os.name == "nt":
            buffer = ctypes.create_unicode_buffer(32768)
            if not ctypes.windll.kernel32.GetModuleFileNameW(loaded._handle, buffer, len(buffer)):
                raise OSError("cannot resolve native library path")
            source = Path(buffer.value)
        else:
            class DlInfo(ctypes.Structure):
                _fields_ = [("name", ctypes.c_char_p), ("base", ctypes.c_void_p),
                            ("symbol", ctypes.c_char_p), ("address", ctypes.c_void_p)]
            dladdr = ctypes.CDLL(None).dladdr
            dladdr.argtypes = [ctypes.c_void_p, ctypes.POINTER(DlInfo)]
            dladdr.restype = ctypes.c_int
            info = DlInfo()
            if not dladdr(ctypes.cast(loaded.pe_board_texture_id, ctypes.c_void_p), ctypes.byref(info)):
                raise OSError("cannot resolve native library path")
            source = Path(os.fsdecode(info.name))
    source = source.resolve()
    data = source.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if _native_snapshots is None:
        _native_snapshots = tempfile.TemporaryDirectory(prefix="pe-texture-")
    # Keep dependencies reachable through loader-relative paths.
    folder = Path(_native_snapshots.name) / hashlib.sha256(str(source.parent).encode()).hexdigest() / digest
    folder.mkdir(parents=True, exist_ok=True)
    for dependency in source.parent.iterdir():
        if dependency != source and dependency.is_file() and any(
                suffix in dependency.name for suffix in (".so", ".dylib", ".dll")):
            link = folder / dependency.name
            if not link.exists():
                try:
                    link.symlink_to(dependency)
                except OSError:
                    pass
    snapshot = folder / source.name
    if not snapshot.exists():
        snapshot.write_bytes(data)
        snapshot.chmod(0o500)
    if os.name == "nt":
        search_handles.append(os.add_dll_directory(str(source.parent)))
    loaded, handles = load_native_library(str(snapshot))
    return loaded, search_handles + handles, digest


class NativeTextures:
    """Call the existing #149 board texture ID at LARGE granularity.

    The caller supplies the path to its own built poker-eval shared library.
    IDs are opaque and only comparable under this same filter and version.
    """

    def __init__(self, library: str):
        self.library, self.dll_directories, digest = _snapshot_native_library(library)
        self.identity = f"pe_board_texture_id/large/v1/sha256:{digest}"
        self.function = self.library.pe_board_texture_id
        self.function.argtypes = (ctypes.c_uint64, ctypes.c_int)
        self.function.restype = ctypes.c_uint64

    def __call__(self, cards: tuple[str, ...]) -> int:
        _cards(cards, 5)
        mask = sum(1 << (CARD_RANKS.index(c[0]) + 13 * CARD_SUITS.index(c[1])) for c in cards)
        # PE_TEXTURE_FILTER_LARGE in board_texture.h
        return int(self.function(mask, 3))


def projection_digest(flop: tuple[str, ...], decision: Decision) -> str:
    """Bind the stable tree projection, including holdings but excluding reach."""
    structure = asdict(decision)
    for combo in structure["combos"]:
        del combo["weight"]
    return canonical_digest({"schema": "pe-ordered-river-projection/v2",
                             "flop": flop, "decision": structure})


def exposure_digest(flop: tuple[str, ...], decision: Decision, definition: str) -> str:
    """Bind study-specific weights to the structural projection."""
    return canonical_digest({"schema": "pe-ordered-river-exposure/v1",
                             "projection": projection_digest(flop, decision),
                             "definition": definition,
                             "weights": [(c.id, c.weight) for c in decision.combos]})


def _port_action(action: Action) -> None:
    descriptor = canonicalize_action_descriptor(action.id)
    kind = descriptor.split(":", 1)[0]
    expected = ("raise" if kind in ("raise_to", "raise_by") else
                "all_in" if kind.startswith("all_in") else kind)
    if expected != action.kind:
        raise ValueError("projection action kind differs from port descriptor")
    if isinstance(action, RoundedAction):
        if (type(action.rounding_chip) is not int or action.rounding_chip <= 0 or
                kind not in ("bet", "raise_by") or not descriptor.endswith("pot")):
            raise ValueError("rounding requires a pot bet or raise-by and a positive integer chip step")

    def pot_size(size, base):
        amount = Fraction(size[:-3]) * base
        if isinstance(action, RoundedAction):
            step = action.rounding_chip
            amount = (amount // step) * step
        return amount
    if kind.startswith("all_in"):
        if not isinstance(action, StackAction):
            raise ValueError("all-in port sizing requires an explicit stack contract")
        stack, minimum = action.stack_before, action.min_raise_before
        if (type(stack) is not int or stack <= 0 or type(minimum) is not int or minimum <= 0
                or action.amount != stack or type(action.pot_before) is not int
                or action.pot_before <= 0 or action.to_call < 0 or action.committed < 0):
            raise ValueError("invalid all-in stack contract")
        if kind == "all_in_call":
            if not 0 < stack <= action.to_call:
                raise ValueError("invalid all-in call")
        else:
            _, size, reopening = descriptor.split(":")
            if not size.endswith("chips"):
                raise ValueError("all-in projection requires exact chip sizing")
            if kind == "all_in_bet":
                if action.to_call or stack > action.pot_before:
                    raise ValueError("invalid pot-limit all-in bet")
                expected, increment = stack, stack
            else:
                if not 0 < action.to_call < stack <= action.pot_before + 2 * action.to_call:
                    raise ValueError("invalid pot-limit all-in raise")
                increment = stack - action.to_call
                expected = stack + action.committed if kind == "all_in_raise_to" else increment
            if Fraction(size[:-5]) != expected or reopening != (
                    "reopens" if increment >= minimum else "no_reopen"):
                raise ValueError("all-in size or reopening differs from stack contract")
    if kind == "bet":
        size = descriptor.split(":", 1)[1]
        if size.endswith("pot"):
            expected_amount = pot_size(size, action.pot_before or 0)
        elif size.endswith("chips"):
            expected_amount = Fraction(size[:-5])
        else:
            raise ValueError("unsupported bet unit in port projection")
        if expected_amount != action.amount or action.to_call != 0:
            raise ValueError("projection bet amount differs from port descriptor")
    if kind in ("raise_to", "raise_by"):
        size = descriptor.split(":", 1)[1]
        pot_raise = kind == "raise_by" and size.endswith("pot")
        if (not size.endswith("chips") and not pot_raise) or action.amount is None:
            raise ValueError("raise projection requires an exact chip descriptor")
        if action.to_call <= 0 or action.committed < 0 or action.amount <= action.to_call:
            raise ValueError("invalid raise projection amounts")
        actual = action.amount + action.committed if kind == "raise_to" else action.amount - action.to_call
        if pot_raise and (type(action.pot_before) is not int or action.pot_before <= 0):
            raise ValueError("pot raise requires a positive pre-action pot")
        expected_size = (pot_size(size, action.pot_before + action.to_call)
                         if pot_raise else Fraction(size[:-5]))
        if expected_size != actual:
            raise ValueError("projection raise amount differs from port descriptor")


def _port_history_targets(port, history: tuple[Action, ...]) -> frozenset[str]:
    """Resolve all nodes reachable after the same ordered public history."""
    pending = [(port.root, 0)]
    seen = set()
    targets = set()
    while pending:
        state, index = pending.pop()
        if (state, index) in seen:
            continue
        seen.add((state, index))
        if index == len(history):
            targets.add(state)
        node = port.nodes[state]
        if node["kind"] in ("chance", "forced"):
            pending.extend((port.apply_chance(state, i), index) for i in range(port.chance_outcome_count(state)))
        elif node["kind"] == "decision" and index < len(history):
            action = history[index]
            if port.players[port.acting_player(state)] != action.seat or node.get("street") != action.street:
                continue
            for i, edge in enumerate(node["actions"]):
                if edge["id"] == action.id:
                    _port_action(action)
                    pending.append((port.apply_action(state, i), index + 1))
    return frozenset(targets)


def snapshot_from_port(port, flop: tuple[str, ...], projections: dict[str, Decision],
                       baseline, strategy, generation: int, *,
                       complete_buckets: bool = False,
                       weight_definition: str | None = None, native_bindings=None,
                       baseline_snapshot=None) -> Snapshot:
    """Bind explicit card projections to existing #455 solver-v3 port nodes.

    The adapter verifies actor, infoset key and ordered action IDs against the
    actual port. Card, history, size and bucket projections must be supplied by
    the tree producer. This does not infer concrete cards from abstract keys.
    """
    rules = {"schema": "pe-ordered-river-rules/v1", "game": GAME, "root_street": "flop",
             "flop": list(flop), "units": "integer_chips_added"}
    if port.game.get("ordered_river_rules") != rules or set(port.players) != {"BB", "BTN"}:
        raise ValueError("port lacks matching explicit PLO4 cash HU rules")
    native_receipts = {}
    native_range_hashes = {}
    if native_bindings is not None:
        from .native_projection import (prepare_native_river_projection, prepare_native_ranges,
                                        verify_native_combo_slots, verify_prepared_native_river_projection)
        if set(native_bindings) != set(projections):
            raise ValueError("native bindings must cover exactly the projected states")
        prepared = {}
        prepared_ranges = {}
        for state, binding in native_bindings.items():
            key = (id(binding.manifest), binding.manifest_digest)
            if key not in prepared:
                prepared[key] = prepare_native_river_projection(
                    binding.manifest, binding.manifest_digest)
            native_receipts[state] = verify_prepared_native_river_projection(
                prepared[key], flop, projections[state], binding.seats, suit_map=binding.suit_map)
            # Range hashes are validated independently and may vary by study.
            del native_receipts[state]["manifest_digest"]
            if (binding.ranges is None) != (binding.combo_indices is None):
                raise ValueError("native ranges and combo indices must be supplied together")
            if binding.ranges is not None:
                range_key = (key, id(binding.ranges), tuple(binding.seats))
                if range_key not in prepared_ranges:
                    prepared_ranges[range_key] = prepare_native_ranges(
                        prepared[key][0], binding.seats, binding.ranges)
                ranges = verify_native_combo_slots(prepared_ranges[range_key], projections[state],
                                                   binding.seats, binding.combo_indices, suit_map=binding.suit_map)
                native_receipts[state]["combo_indices"] = ranges["combo_indices"]
                native_range_hashes[state] = ranges["range_hashes"]
    decisions = []
    # Ordered histories are shared by many runouts. Walk the port once per
    # distinct history, keeping the cache local to this immutable binding pass.
    history_targets = {}
    for state, decision in sorted(projections.items()):
        node = port.nodes.get(state)
        if not node or node["kind"] != "decision":
            raise ValueError("projection does not identify a decision node")
        if node.get("street") != "river" or node.get("ordered_board") != list(flop + (decision.turn, decision.river)):
            raise ValueError("projection board or street differs from port node")
        if decision.history not in history_targets:
            history_targets[decision.history] = _port_history_targets(port, decision.history)
        if state not in history_targets[decision.history]:
            raise ValueError("projection history differs from reachable port path")
        if node.get("ordered_river_projection_digest") != projection_digest(flop, decision):
            raise ValueError("projection is not bound to the port node")
        if weight_definition is not None:
            bindings = strategy.get("ordered_river_exposure_digests", {}) if isinstance(strategy, dict) else {}
            if bindings.get(state) != exposure_digest(flop, decision, weight_definition):
                raise ValueError("exposure is not bound to the strategy generation")
        if port.players[port.acting_player(state)] != decision.actor:
            raise ValueError("projection actor differs from port")
        if node["infoset"] != decision.infoset or port.infoset_key(state) != stable_infoset_key(decision.infoset):
            raise ValueError("projection infoset differs from port")
        ids = tuple(a["id"] for a in node["actions"])
        if ids != tuple(a.id for a in decision.actions):
            raise ValueError("projection action order differs from port")
        for action in decision.actions:
            _port_action(action)
        decisions.append(decision)
    tree_digest = canonical_digest(port.game)
    if native_bindings is not None:
        tree_digest = canonical_digest({"schema": "pe-native-bound-river-tree/v1",
                                         "port": tree_digest, "native": native_receipts})
    strategy_digest = canonical_digest(strategy)
    if native_range_hashes:
        strategy_digest = canonical_digest({"schema": "pe-native-bound-river-strategy/v1",
                                            "strategy": strategy_digest,
                                            "ranges": native_range_hashes})
    baseline_digest = canonical_digest(baseline)
    if baseline_snapshot is not None:
        if (baseline_snapshot.tree_digest != tree_digest or
                baseline_snapshot.unbound_strategy_digest != baseline_digest):
            raise ValueError("baseline snapshot differs from the declared baseline or tree")
        baseline_digest = baseline_snapshot.strategy_digest
    elif native_range_hashes:
        if baseline_digest != canonical_digest(strategy):
            raise ValueError("native-bound scenario requires the baseline snapshot")
        baseline_digest = strategy_digest
    return Snapshot(flop, tuple(decisions), tree_digest, strategy_digest,
                    generation, baseline_digest, complete_buckets=complete_buckets,
                    weight_definition=weight_definition, projection_bound=True,
                    unbound_strategy_digest=canonical_digest(strategy))


def _cards(cards: tuple[str, ...], count: int | None = None) -> set[str]:
    if count is not None and len(cards) != count:
        raise ValueError(f"expected {count} cards")
    if any(c not in _CARD_SET for c in cards) or len(set(cards)) != len(cards):
        raise ValueError("invalid or duplicate cards")
    return set(cards)


def _action(action: Action) -> None:
    if action.seat not in ("BB", "BTN") or action.street not in ("flop", "turn", "river"):
        raise ValueError("invalid action seat or street")
    if not action.id or action.kind not in ("check", "fold", "call", "bet", "raise", "all_in"):
        raise ValueError("invalid action identity or kind")
    if any(type(n) is not int or n < 0 for n in (action.to_call, action.committed)):
        raise ValueError("invalid action commitment")
    if action.kind in ("bet", "raise", "all_in"):
        if type(action.amount) is not int or action.amount <= 0:
            raise ValueError("sized action needs positive integer amount")
        if type(action.pot_before) is not int or action.pot_before <= 0:
            raise ValueError("sized action needs positive pre-action pot")
        if action.kind == "bet" and action.amount > action.pot_before:
            raise ValueError("bet exceeds pot")
        if action.kind == "raise" and not (
            0 < action.to_call < action.amount <= action.pot_before + 2 * action.to_call
        ):
            raise ValueError("raise exceeds legal pot-limit size or lacks a call")
    elif action.amount is not None:
        raise ValueError("unsized action cannot carry a bet amount")


def _validate(snapshot: Snapshot, selection: Selection) -> set[str]:
    if snapshot.game != GAME or selection.actor not in ("BB", "BTN"):
        raise ValueError("unsupported game or actor")
    for key in ("tree_digest", "strategy_digest", "baseline_digest"):
        value = getattr(snapshot, key)
        if not isinstance(value, str) or not _DIGEST.fullmatch(value) or value != getattr(selection, key):
            raise ValueError(f"stale or invalid {key}")
    if (type(snapshot.generation) is not int or type(selection.generation) is not int
            or snapshot.generation < 0 or snapshot.generation != selection.generation):
        raise ValueError("stale or invalid strategy generation")
    flop = _cards(snapshot.flop, 3)
    dead = _cards(selection.dead)
    if flop & dead:
        raise ValueError("dead card on flop")
    if len(selection.known_hands) > 2:
        raise ValueError("at most two known PLO4 hands")
    for hand in selection.known_hands:
        cards = _cards(hand, 4)
        if cards & (flop | dead):
            raise ValueError("known hand overlaps board or dead cards")
        dead |= cards
    if selection.actor_known_hand:
        actor_hand = _cards(selection.actor_known_hand, 4)
        if not any(actor_hand == set(hand) for hand in selection.known_hands):
            raise ValueError("actor known hand must be one of the known hands")
    if selection.mode not in ("single", "list", "all", "texture"):
        raise ValueError("unsupported selection mode")
    if selection.mode == "single" and len(selection.runouts) != 1:
        raise ValueError("single mode requires one ordered runout")
    if selection.mode == "list" and not selection.runouts:
        raise ValueError("list mode requires ordered runouts")
    if selection.mode not in ("single", "list") and selection.runouts:
        raise ValueError("runouts are only valid for single or list mode")
    if (selection.mode == "texture") != bool(selection.textures):
        raise ValueError("texture mode requires texture IDs and only texture mode accepts them")
    if any(type(t) is not int or t < 0 for t in selection.textures):
        raise ValueError("invalid texture ID")
    if any(not isinstance(combo, str) or not combo for combo in selection.combo_ids):
        raise ValueError("invalid combo ID")
    if len(set(selection.runouts)) != len(selection.runouts) or len(set(selection.combo_ids)) != len(selection.combo_ids):
        raise ValueError("duplicate runout or combo ID")
    if (any(not isinstance(b, str) or not b for b in selection.accepted_buckets)
            or len(set(selection.accepted_buckets)) != len(selection.accepted_buckets)):
        raise ValueError("invalid or duplicate accepted bucket")
    for pair in selection.runouts:
        _cards(pair, 2)
    for action in selection.history:
        _action(action)
    return flop | dead


def _row(decision: Decision, combo: Combo) -> dict:
    return {
        "turn": decision.turn, "river": decision.river, "actor": decision.actor,
        "history": [asdict(a) for a in decision.history],
        "infoset": decision.infoset, "infoset_key": stable_infoset_key(decision.infoset),
        "combo": combo.id, "cards": list(combo.cards), "bucket": decision.bucket,
        "actions": [asdict(a) for a in decision.actions],
    }


def resolve(snapshot: Snapshot, selection: Selection,
            texture_id: Callable[[tuple[str, ...]], int] | None = None) -> dict:
    """Resolve without modifying the snapshot. Unknown reach is represented by null."""
    blocked = _validate(snapshot, selection)
    actor_hand = set(selection.actor_known_hand)
    private_blocked = blocked - actor_hand

    def private_compatible(cards):
        holding = set(cards)
        return not (holding & private_blocked) and (not actor_hand or holding == actor_hand)
    if selection.mode == "texture" and (texture_id is None or not getattr(texture_id, "identity", None)):
        raise ValueError("texture selection requires an identified existing texture provider")
    public = set(snapshot.flop)
    candidates = set(permutations((c for c in DECK if c not in public), 2))
    legal = {p for p in candidates if not (set(p) & blocked)}
    requested = set(selection.runouts)
    if requested - candidates:
        raise ValueError("requested runout overlaps flop")
    if requested - legal:
        raise ValueError("requested runout contains a blocked card")
    if selection.mode == "texture":
        wanted = {p for p in legal if texture_id(snapshot.flop + p) in selection.textures}
    elif selection.mode in ("single", "list"):
        wanted = requested
    else:
        wanted = legal

    all_rows = []
    seen = set()
    infoset_actions = {}
    combo_cards = {}
    bucket_actions = {}
    for d in snapshot.decisions:
        if (d.turn, d.river) not in candidates:
            raise ValueError("snapshot has invalid ordered board")
        if d.actor not in ("BB", "BTN") or not d.infoset or not d.actions or not d.combos:
            raise ValueError("incomplete decision identity")
        if len({a.id for a in d.actions}) != len(d.actions):
            raise ValueError("duplicate legal action ID")
        for a in d.history + d.actions:
            _action(a)
        if any(a.seat != d.actor or a.street != "river" for a in d.actions):
            raise ValueError("target legal action has wrong actor or street")
        if d.infoset in infoset_actions and infoset_actions[d.infoset] != d.actions:
            raise ValueError("inconsistent action order for infoset")
        infoset_actions[d.infoset] = d.actions
        if d.bucket:
            if not snapshot.complete_buckets:
                raise ValueError("abstract bucket membership is not complete")
            if d.bucket in bucket_actions and bucket_actions[d.bucket] != d.actions:
                raise ValueError("inconsistent action order for bucket")
            bucket_actions[d.bucket] = d.actions
        for c in d.combos:
            cards = _cards(c.cards, 4)
            if not c.id or cards & (public | {d.turn, d.river}):
                raise ValueError("snapshot combo overlaps board or has no identity")
            if c.weight is not None and (type(c.weight) not in (int, float)
                                         or not math.isfinite(c.weight) or c.weight < 0):
                raise ValueError("invalid reach weight")
            identity = (d.infoset, c.id)
            if identity in combo_cards and combo_cards[identity] != cards:
                raise ValueError("combo identity maps to inconsistent cards")
            combo_cards[identity] = cards
            key = (d.turn, d.river, d.history, d.actor, d.infoset, c.id)
            if key in seen:
                raise ValueError("duplicate decision combo")
            seen.add(key)
            all_rows.append((d, c))

    selected = set()
    structural = set()
    reasons = {"runout": 0, "history": 0, "actor": 0, "combo": 0, "blocker": 0}
    for i, (d, c) in enumerate(all_rows):
        if (d.turn, d.river) not in wanted:
            reasons["runout"] += 1
        elif not private_compatible(c.cards):
            reasons["blocker"] += 1
        elif d.history != selection.history:
            reasons["history"] += 1
        elif d.actor != selection.actor:
            reasons["actor"] += 1
        else:
            structural.add((d.turn, d.river, d.history, d.actor, d.infoset))
            if selection.combo_ids and c.id not in selection.combo_ids:
                reasons["combo"] += 1
            else:
                selected.add(i)
    # An explicit list must never silently apply only its recognized subset.
    # Match before bucket expansion so acceptance cannot hide a missing ID.
    unmatched_combo_ids = sorted(set(selection.combo_ids) - {all_rows[i][1].id for i in selected})
    structural_count = len(structural)
    buckets = {all_rows[i][0].bucket for i in selected} - {None}
    extra = {i for i, (d, _) in enumerate(all_rows) if d.bucket in buckets} - selected
    collisions = sorted({all_rows[i][0].bucket for i in extra})
    # A whole-bucket opt-in may include additional legal decisions, but cannot
    # make a blocked board or private combination compatible with the request.
    # Refuse the bucket when the backend cannot isolate those members.
    blocked_bucket_rows = {
        i for i in extra
        if (all_rows[i][0].turn, all_rows[i][0].river) not in legal
        or not private_compatible(all_rows[i][1].cards)
    }
    if set(selection.accepted_buckets) - bucket_actions.keys():
        raise ValueError("accepted bucket is absent from snapshot")
    accepted = buckets if selection.whole_buckets else set(selection.accepted_buckets)
    refused = bool(unmatched_combo_ids or
                   extra and (collisions and set(collisions) - accepted or blocked_bucket_rows))
    if refused:
        selected = set()
    elif extra:
        selected |= extra

    def row_key(row: dict) -> tuple:
        return (row["turn"], row["river"], row["infoset"], row["combo"],
                canonical_digest(row["history"]))

    rows = sorted((_row(*all_rows[i]) for i in selected), key=row_key)
    weight_known = bool(snapshot.weight_definition) and all(c.weight is not None for _, c in all_rows)
    projected = {(d.turn, d.river) for d in snapshot.decisions
                 if d.actor == selection.actor and d.history == selection.history} & wanted
    unrepresented = wanted - projected
    selected_mass = math.fsum(all_rows[i][1].weight for i in selected) if weight_known else None
    excluded_mass = math.fsum(c.weight for i, (_, c) in enumerate(all_rows) if i not in selected) if weight_known else None
    request = asdict(selection)
    for field in ("runouts", "textures", "combo_ids", "dead", "accepted_buckets"):
        request[field] = sorted(request[field])
    request["known_hands"] = sorted(sorted(hand) for hand in request["known_hands"])
    request["actor_known_hand"] = sorted(request["actor_known_hand"])
    request_hash = canonical_digest({"schema": SCHEMA, "game": snapshot.game,
                                     "flop": snapshot.flop, "selection": request,
                                     "texture_provider": getattr(texture_id, "identity", None)
                                     if selection.mode == "texture" else None})
    resolution_hash = canonical_digest(rows)
    projection_weights = sorted(
        ({"decision": asdict(d) | {"combos": []}, "combo": asdict(c)} for d, c in all_rows),
        key=canonical_digest,
    )
    additional_by_bucket = {}
    for i in extra:
        additional_by_bucket.setdefault(all_rows[i][0].bucket, []).append(i)
    collision_details = []
    for bucket in collisions:
        additional = additional_by_bucket[bucket]
        collision_details.append({
            "bucket": bucket, "accepted": bucket in accepted,
            "additional_rows": len(additional),
            "blocked_rows": sum(i in blocked_bucket_rows for i in additional),
            "additional_mass": (math.fsum(all_rows[i][1].weight for i in additional)
                                if weight_known else None),
        })
    # Partial native locks leave unselected combo columns free. A shared
    # combo slot must still be selected at every public occurrence.
    pairs = {(r["infoset"], r["combo"]) for r in rows}
    names = {name for name, _ in pairs}
    selected_occurrences = {(r["turn"], r["river"], r["actor"], canonical_digest(r["history"]),
                             r["infoset"], r["combo"]) for r in rows}
    slots = {}
    for d, c in all_rows:
        if d.infoset not in names:
            continue
        slot = slots.setdefault(d.infoset, {"missing_combos": set(), "unselected_occurrences": []})
        if (d.infoset, c.id) not in pairs:
            slot["missing_combos"].add(c.id)
        else:
            occurrence = (d.turn, d.river, d.actor, canonical_digest([asdict(a) for a in d.history]),
                          d.infoset, c.id)
            if occurrence not in selected_occurrences:
                slot["unselected_occurrences"].append(
                    {"turn": d.turn, "river": d.river, "actor": d.actor, "combo": c.id})
    conflicts = [{"infoset": name, "missing_combos": sorted(slot["missing_combos"]),
                  "unselected_occurrences": sorted(slot["unselected_occurrences"],
                                                   key=canonical_digest)}
                 for name, slot in sorted(slots.items())
                 if slot["unselected_occurrences"]]
    # Condition on the requested facing decision, not on all supplied rows.
    # Bucket expansion may also select rows outside this scope.
    scoped = {i for i, (d, c) in enumerate(all_rows)
              if (d.turn, d.river) in wanted and d.actor == selection.actor
              and d.history == selection.history and private_compatible(c.cards)}
    by_runout = {}
    for i in scoped:
        d, c = all_rows[i]
        by_runout.setdefault((d.turn, d.river), []).append((i, c))
    missing_runouts = wanted - by_runout.keys()
    has_weights = bool(snapshot.weight_definition) and all(all_rows[i][1].weight is not None for i in scoped)
    def scoped_mass(indices):
        return math.fsum(all_rows[i][1].weight for i in indices) if has_weights else None
    observed_mass = scoped_mass(scoped)
    selected_mass_in_scope = scoped_mass(scoped & selected)
    uncovered_mass = scoped_mass(scoped - selected)
    exposure = {
        "scope": "requested runouts, matching actor and history, compatible supplied combos",
        "weight_definition": snapshot.weight_definition,
        "observed_rows": len(scoped), "selected_rows": len(scoped & selected),
        "positive_weight_rows": (sum(all_rows[i][1].weight > 0 for i in scoped) if has_weights else None),
        "selected_outside_scope_rows": len(selected - scoped),
        "observed_mass": observed_mass, "selected_mass": selected_mass_in_scope,
        "uncovered_observed_mass": uncovered_mass,
        "unrepresented_runouts": len(missing_runouts),
        "unrepresented_digest": canonical_digest(sorted(missing_runouts)),
        "conditional_selected_fraction": (selected_mass_in_scope / observed_mass
            if has_weights and observed_mass and not missing_runouts else None),
        "coverage": "supplied rows only; missing runout mass unknown",
        "runouts": [{"turn": turn, "river": river, "rows": len(entries),
                     "selected_rows": sum(i in selected for i, _ in entries),
                     "mass": scoped_mass(i for i, _ in entries),
                     "selected_mass": scoped_mass(i for i, _ in entries if i in selected)}
                    for (turn, river), entries in sorted(by_runout.items())],
    }
    return {
        "schema": SCHEMA, "selector_version": VERSION, "mode": "dry_run",
        "request_digest": request_hash, "resolved_digest": resolution_hash,
        "projection_weights_digest": canonical_digest(projection_weights),
        "tree_digest": snapshot.tree_digest, "strategy_digest": snapshot.strategy_digest,
        "baseline_digest": snapshot.baseline_digest, "generation": snapshot.generation,
        "texture_provider": getattr(texture_id, "identity", None) if selection.mode == "texture" else None,
        "size_convention": "integer units added; pot_before immediately before action; exact equality",
        "weight_definition": snapshot.weight_definition,
        "capabilities": {"selection": True, "application": False},
        "counts": {"candidates": len(candidates), "legal": len(legal), "requested": len(wanted),
                   "structural": structural_count, "infosets": len({r["infoset"] for r in rows}),
                   "combos": len({(r["infoset"], r["combo"]) for r in rows}),
                   "proposed_locks": len({(r["infoset"], r["combo"]) for r in rows}),
                   "applied_locks": 0, "extra_bucket_rows": len(extra)},
        "mass": {"selected": selected_mass, "excluded": excluded_mass,
                 "inaccessible": None, "unknown": None if not weight_known or unrepresented else 0},
        "mass_scope": "supplied projection weights only; unrepresented reach is unknown",
        "conditional_exposure": exposure,
        "coverage": {"requested_runouts": len(wanted), "projected_runouts": len(projected),
                     "unrepresented_runouts": len(unrepresented),
                     "unrepresented_digest": canonical_digest(sorted(unrepresented)),
                     "tree_completeness": "unverified"},
        "excluded_reasons": reasons, "unmatched_combo_ids": unmatched_combo_ids,
        "bucket_collisions": collisions,
        "bucket_collision_details": collision_details,
        "detached_native_preview": {"eligible": bool(rows) and not conflicts and not refused,
                                    "slot_conflicts": conflicts,
                                    "free_combos": {name: sorted(slot["missing_combos"])
                                                    for name, slot in sorted(slots.items())
                                                    if slot["missing_combos"]}},
        "abstention_reasons": (["unmatched_combo_ids"] if unmatched_combo_ids else
                               ["blocked_abstract_bucket"] if refused and blocked_bucket_rows else
                               ["partial_abstract_bucket"] if refused else
                               ["no_matching_decisions"] if not selected else []),
        "rows": rows,
    }
