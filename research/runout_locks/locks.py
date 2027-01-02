"""Transactional lock compilation into detached, native v3 storage.

This adapter owns its storage. It does not attach it to a running CFR solver
or assert that a traversal propagates its locks. PE_INFOSET_LOCKED freezes
the entire infoset, so partial combo selections cannot be written faithfully.
"""
from __future__ import annotations

import ctypes as C
import math
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from threading import Lock
from typing import ClassVar

from research.strategic_constraints.analysis_contract import (
    canonical_digest,
    stable_infoset_key,
)

from .selector import Selection, Snapshot, load_native_library, resolve

PE_INFOSET_LOCKED = 1
PE_INFOSET_PARTIAL_LOCKED = 8
PE_VALUES_LOCKED = 3
INVALID_ID = 0xFFFFFFFF
TOLERANCE = 1e-9


class UnsupportedPolicy(ValueError):
    """The requested policy cannot be faithfully represented by this backend."""


class LockConflict(ValueError):
    """A selected infoset already has a different lock."""


class TransactionCancelled(RuntimeError):
    """No staged storage was published."""


class StaleStore(RuntimeError):
    """The store changed during preparation."""


@dataclass(frozen=True)
class ComboPolicy:
    """Explicit action probabilities for every selected (infoset, combo)."""
    identity: str
    distributions: Mapping[tuple[str, str], Mapping[str, float]]


@dataclass(frozen=True)
class PartialNode:
    """Fixed action probabilities; residual is split uniformly over other actions."""
    fixed: Mapping[str, float]
    residual: str


@dataclass(frozen=True)
class NodePolicy:
    """An explicit node instruction, never inferred from observed frequencies."""
    identity: str
    nodes: Mapping[str, PartialNode]


@dataclass(frozen=True)
class AggregateConstraint:
    identity: str


@dataclass(frozen=True)
class ObservedFrequency:
    identity: str


class _Meta(C.Structure):
    _fields_ = [
        ("key", C.c_uint64), ("offset", C.c_uint64),
        ("actions", C.c_uint16), ("combos", C.c_uint32),
        ("street", C.c_int8), ("flags", C.c_uint8), ("reserved", C.c_uint8 * 2),
    ]


class _Library:
    def __init__(self, path: str):
        self.lib, self.dll_directories = load_native_library(path)
        signatures = {
            "pe_storage_create": ([C.c_size_t], C.c_void_p),
            "pe_storage_destroy": ([C.c_void_p], None),
            "pe_storage_resolve": ([C.c_void_p, C.c_uint64, C.c_uint16, C.c_uint32, C.c_int8], C.c_uint32),
            "pe_storage_values": ([C.c_void_p, C.c_uint32, C.c_int], C.POINTER(C.c_double)),
            "pe_storage_values_const": ([C.c_void_p, C.c_uint32, C.c_int], C.POINTER(C.c_double)),
            "pe_storage_set_flags": ([C.c_void_p, C.c_uint32, C.c_uint8, C.c_uint8], C.c_int),
            "pe_storage_meta": ([C.c_void_p, C.c_uint32], C.POINTER(_Meta)),
        }
        for name, (args, result) in signatures.items():
            fn = getattr(self.lib, name)
            fn.argtypes, fn.restype = args, result


def _probabilities(values, expected: int) -> tuple[float, ...]:
    values = tuple(values)
    if len(values) != expected:
        raise ValueError("wrong probability array shape")
    if any(isinstance(v, bool) or not isinstance(v, (int, float))
           or not math.isfinite(v) or not 0 <= v <= 1 for v in values):
        raise ValueError("probabilities must be finite and in [0, 1]")
    return tuple(float(v) for v in values)


def _distribution(values, actions: int, combos: int) -> tuple[float, ...]:
    values = _probabilities(values, actions * combos)
    for combo in range(combos):
        if abs(sum(values[a * combos + combo] for a in range(actions)) - 1) > TOLERANCE:
            raise ValueError("each combo must sum to one")
    return values


def _lock_distribution(values, actions, combos):
    values = tuple(values)
    if len(values) != actions * combos:
        raise ValueError("wrong lock array shape")
    for c in range(combos):
        column = tuple(values[a * combos + c] for a in range(actions))
        if all(type(p) in (int, float) and p == -1 for p in column):
            continue
        _distribution(column, actions, 1)
    return values


def _merge_locks(name, left, right, actions, combos):
    if left is None:
        return right
    result = list(left)
    for c in range(combos):
        old, new = left[c], right[c]
        if new < 0:
            continue
        if old >= 0 and any(left[a * combos + c] != right[a * combos + c] for a in range(actions)):
            raise LockConflict(f"conflicting lock for {name}, combo slot {c}")
        for a in range(actions):
            result[a * combos + c] = right[a * combos + c]
    return tuple(result)


def _layout(snapshot: Snapshot):
    layouts = {}
    key_names = {}
    for d in snapshot.decisions:
        key = stable_infoset_key(d.infoset)
        if key in key_names and key_names[key] != d.infoset:
            raise ValueError("infoset key collision")
        key_names[key] = d.infoset
        actions = tuple(a.id for a in d.actions)
        if not actions or len(actions) > 65535 or len(set(actions)) != len(actions):
            raise ValueError("invalid action layout")
        if d.infoset not in layouts:
            layouts[d.infoset] = (key, actions, {})
        _, old_actions, combos = layouts[d.infoset]
        if old_actions != actions:
            raise ValueError("inconsistent action order")
        for combo in d.combos:
            if combo.id in combos and combos[combo.id] != combo.cards:
                raise ValueError("inconsistent combo identity")
            combos[combo.id] = combo.cards
    result = {}
    for name, (key, actions, combos) in layouts.items():
        if not combos or len(combos) > 16777216:
            raise ValueError("invalid combo count")
        result[name] = (key, actions, tuple(sorted(combos)))
    return result


class _Storage:
    def __init__(self, library: _Library, layout, locks):
        self.library = library
        self.pointer = library.lib.pe_storage_create(len(layout))
        self.ids = {}
        if not self.pointer:
            raise MemoryError("native storage creation failed")
        try:
            for name in sorted(layout):
                key, actions, combos = layout[name]
                ident = library.lib.pe_storage_resolve(self.pointer, key, len(actions), len(combos), 3)
                if ident == INVALID_ID:
                    raise RuntimeError("native infoset resolution failed")
                self.ids[name] = ident
            for name, values in sorted(locks.items()):
                ident = self.ids[name]
                span = library.lib.pe_storage_values(self.pointer, ident, PE_VALUES_LOCKED)
                if not span:
                    raise MemoryError("native locked span allocation failed")
                for i, value in enumerate(values):
                    span[i] = value
                _, actions, combos = layout[name]
                flag = PE_INFOSET_PARTIAL_LOCKED if any(v < 0 for v in values) else PE_INFOSET_LOCKED
                if library.lib.pe_storage_set_flags(self.pointer, ident, flag, 0):
                    raise RuntimeError("native lock flag write failed")
                if self.read(name, len(values)) != values:
                    raise RuntimeError("native locked span verification failed")
        except BaseException:
            self.close()
            raise

    def read(self, name, size):
        ident = self.ids[name]
        meta = self.library.lib.pe_storage_meta(self.pointer, ident)
        if not meta or not (meta.contents.flags & (PE_INFOSET_LOCKED | PE_INFOSET_PARTIAL_LOCKED)):
            return None
        span = self.library.lib.pe_storage_values_const(self.pointer, ident, PE_VALUES_LOCKED)
        if not span:
            raise RuntimeError("locked flag has no native values")
        return tuple(span[i] for i in range(size))

    def close(self):
        if self.pointer:
            self.library.lib.pe_storage_destroy(self.pointer)
            self.pointer = None


class NativeLockStore:
    """Detached native storage with atomic publication to its Python owner.

    Existing locks use action-major arrays keyed by existing infoset name.
    No pointer is exposed, and no running solver is modified. Use as a
    context manager or call close() to release native memory.
    """
    capabilities: ClassVar[dict] = {
        "backend": "pe-storage-f64-detached/v1",
        "explicit_combo": True, "partial_node_uniform_residual": True,
        "partial_combos": True,
        "aggregate": False, "observed_frequency": False,
        "live_cfr": False, "atomic_publication": True,
    }

    def __init__(self, library: str, snapshot: Snapshot, existing=None, *, allow_synthetic=False):
        if not snapshot.projection_bound and not allow_synthetic:
            raise UnsupportedPolicy("native locks require a bound port projection or explicit synthetic mode")
        self.snapshot = snapshot
        self._fingerprint = canonical_digest(asdict(snapshot))
        self._layout = _layout(snapshot)
        self._library = _Library(library)
        self._mutex = Lock()
        self._revision = 0
        self._locks = {}
        for name, values in (existing or {}).items():
            if name not in self._layout:
                raise ValueError("unknown existing infoset")
            _, actions, combos = self._layout[name]
            self._locks[name] = _lock_distribution(values, len(actions), len(combos))
            if all(v < 0 for v in self._locks[name]):
                raise ValueError("empty existing lock")
        self._storage = _Storage(self._library, self._layout, self._locks)

    def close(self):
        with self._mutex:
            if self._storage is not None:
                self._storage.close()
                self._storage = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def native_locks(self):
        """Read back flags and locked arrays from native storage."""
        with self._mutex:
            if self._storage is None:
                raise RuntimeError("store is closed")
            return {name: self._storage.read(name, len(actions) * len(combos))
                    for name, (_, actions, combos) in self._layout.items()
                    if self._storage.read(name, len(actions) * len(combos)) is not None}

    @staticmethod
    def _check_receipt(expected, actual, fields):
        """Check immutable replay identity before staging any native writes.

        Revision and applied counts describe the original store, so they are
        deliberately excluded from replay identity.
        """
        if expected is not None and (not isinstance(expected, dict) or
                any(field not in expected or expected[field] != actual[field] for field in fields)):
            raise StaleStore("lock replay receipt does not match the resolved request")

    def apply(self, selection: Selection, policy, *, texture_id=None,
              cancel: Callable[[], bool] | None = None, target="detached", expected_receipt=None):
        """Resolve again, validate all writes, stage, then atomically publish."""
        if target != "detached":
            raise UnsupportedPolicy("live CFR attachment and propagation are unavailable")
        if not isinstance(policy, (ComboPolicy, NodePolicy)):
            raise UnsupportedPolicy("aggregate or observed frequencies cannot be compiled into policies")
        if not isinstance(policy.identity, str) or not policy.identity:
            raise ValueError("explicit policy identity is required")
        if canonical_digest(asdict(self.snapshot)) != self._fingerprint:
            raise StaleStore("source snapshot changed")
        resolution = resolve(self.snapshot, selection, texture_id)
        if resolution["abstention_reasons"]:
            raise UnsupportedPolicy(", ".join(resolution["abstention_reasons"]))
        compiled, policy_digest = self._compile(resolution, policy)
        identity = {"schema": "pe-runout-lock-transaction/v1", "backend": self.capabilities["backend"],
                    "request_digest": resolution["request_digest"],
                    "resolved_digest": resolution["resolved_digest"],
                    "projection_weights_digest": resolution["projection_weights_digest"], "policy_digest": policy_digest,
                    "policy_identity": policy.identity}
        self._check_receipt(expected_receipt, identity, tuple(identity))
        revision, changed = self._publish(compiled, cancel)
        return {**identity, "revision": revision,
            "applied_infosets": len(changed),
            "applied_combos": sum(changed.values()),
            "live_cfr": False,
        }

    def apply_batch(self, requests, *, texture_id=None, cancel=None, target="detached", expected_receipt=None):
        """Publish explicit (selection, policy) requests as one detached transaction.

        Every selection resolves against the complete snapshot. Conflicts or
        cancellation leave all requests unpublished. Identical writes coalesce.
        """
        if target != "detached":
            raise UnsupportedPolicy("live CFR attachment and propagation are unavailable")
        if canonical_digest(asdict(self.snapshot)) != self._fingerprint:
            raise StaleStore("source snapshot changed")
        compiled, entries = {}, []
        for selection, policy in requests:
            if cancel is not None and cancel():
                raise TransactionCancelled("lock transaction cancelled")
            if not isinstance(policy, (ComboPolicy, NodePolicy)):
                raise UnsupportedPolicy("aggregate or observed frequencies cannot be compiled into policies")
            if not isinstance(policy.identity, str) or not policy.identity:
                raise ValueError("explicit policy identity is required")
            resolution = resolve(self.snapshot, selection, texture_id)
            if resolution["abstention_reasons"]:
                raise UnsupportedPolicy(", ".join(resolution["abstention_reasons"]))
            writes, digest = self._compile(resolution, policy)
            for name, values in writes.items():
                _, actions, combos = self._layout[name]
                compiled[name] = _merge_locks(name, compiled.get(name), values, len(actions), len(combos))
            entries.append({"request_digest": resolution["request_digest"],
                            "resolved_digest": resolution["resolved_digest"],
                            "projection_weights_digest": resolution["projection_weights_digest"],
                            "policy_identity": policy.identity, "policy_digest": digest})
        if not entries:
            raise ValueError("empty lock batch")
        entries = sorted(entries, key=canonical_digest)
        identity = {"schema": "pe-runout-lock-batch/v1", "backend": self.capabilities["backend"],
                    "entries": entries, "batch_digest": canonical_digest(entries)}
        self._check_receipt(expected_receipt, identity, tuple(identity))
        revision, changed = self._publish(compiled, cancel)
        return {**identity, "revision": revision,
                "applied_infosets": len(changed),
                "applied_combos": sum(changed.values()), "live_cfr": False}

    def _publish(self, compiled, cancel):
        """Stage and publish a validated set of infoset writes once."""

        def check_cancel():
            if cancel is not None and cancel():
                raise TransactionCancelled("lock transaction cancelled")

        check_cancel()
        with self._mutex:
            if self._storage is None:
                raise RuntimeError("store is closed")
            revision, prior = self._revision, self._locks.copy()
        changed, merged = {}, prior.copy()
        for name, values in sorted(compiled.items()):
            check_cancel()
            _, actions, combos = self._layout[name]
            combined = _merge_locks(name, prior.get(name), values, len(actions), len(combos))
            old = prior.get(name)
            count = sum(combined[c] >= 0 and (old is None or old[c] < 0) for c in range(len(combos)))
            if count:
                changed[name] = count
                merged[name] = combined
        staged = None
        try:
            if changed:
                staged = _Storage(self._library, self._layout, merged)
            check_cancel()
            with self._mutex:
                if self._storage is None or revision != self._revision:
                    raise StaleStore("store changed during transaction")
                if canonical_digest(asdict(self.snapshot)) != self._fingerprint:
                    raise StaleStore("source snapshot changed")
                if staged is not None:
                    old = self._storage
                    self._storage, staged = staged, None
                    self._locks = merged
                    self._revision += 1
                    old.close()
                revision = self._revision
        finally:
            if staged is not None:
                staged.close()
        return revision, changed

    def _compile(self, resolution, policy):
        rows = resolution["rows"]
        if canonical_digest(rows) != resolution["resolved_digest"]:
            raise ValueError("resolution digest mismatch")
        pairs = {(r["infoset"], r["combo"]) for r in rows}
        names = {name for name, _ in pairs}
        # A shared infoset/combination can occur at multiple ordered decisions.
        # Every occurrence must be selected before writing the shared slot.
        def occurrence(turn, river, actor, history, name, combo):
            return (turn, river, actor, canonical_digest(history), name, combo)
        selected = {occurrence(r["turn"], r["river"], r["actor"], r["history"], r["infoset"], r["combo"])
                    for r in rows}
        for d in self.snapshot.decisions:
            for combo in d.combos:
                if (d.infoset, combo.id) in pairs:
                    key = occurrence(d.turn, d.river, d.actor, [asdict(a) for a in d.history],
                                     d.infoset, combo.id)
                    if key not in selected:
                        raise UnsupportedPolicy("shared infoset also covers an unselected decision")

        distributions = {}
        if isinstance(policy, ComboPolicy):
            if set(policy.distributions) != pairs:
                raise ValueError("explicit combo policy must cover exactly the selected combos")
            distributions = dict(policy.distributions)
        else:
            if set(policy.nodes) != names:
                raise ValueError("node policy must cover exactly the selected infosets")
            for name in sorted(names):
                _, actions, combos = self._layout[name]
                node = policy.nodes[name]
                if not isinstance(node, PartialNode) or node.residual != "uniform_unfixed":
                    raise UnsupportedPolicy("only declared uniform_unfixed residual is supported")
                if not node.fixed or not set(node.fixed) < set(actions):
                    raise ValueError("partial rule must fix a proper nonempty subset of legal actions")
                fixed = dict(zip(node.fixed, _probabilities(node.fixed.values(), len(node.fixed))))
                residual = 1 - sum(fixed.values())
                if residual < 0:
                    raise ValueError("fixed action probabilities exceed one")
                rest = residual / (len(actions) - len(fixed))
                for combo in combos:
                    if (name, combo) in pairs:
                        distributions[name, combo] = {a: fixed.get(a, rest) for a in actions}
        compiled = {}
        for name in sorted(names):
            _, actions, combos = self._layout[name]
            for combo in combos:
                if (name, combo) in pairs and set(distributions[name, combo]) != set(actions):
                    raise ValueError("policy action IDs do not match legal actions")
            values = [distributions[name, combo][action] if (name, combo) in pairs else -1.
                      for action in actions for combo in combos]
            compiled[name] = _lock_distribution(values, len(actions), len(combos))
        digest = canonical_digest({"schema": "pe-explicit-lock-policy/v1",
                                   "kind": type(policy).__name__, "identity": policy.identity,
                                   "arrays": compiled})
        return compiled, digest
