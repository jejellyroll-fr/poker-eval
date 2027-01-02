"""Standard-library native storage transaction smoke tests for CTest."""
from dataclasses import replace
import os
import unittest

from research.runout_locks.benchmark import fixture
from research.runout_locks.locks import (
    AggregateConstraint, LockConflict, NativeLockStore, NodePolicy, PartialNode,
    StaleStore, TransactionCancelled, UnsupportedPolicy,
)
from research.runout_locks.manifest import audit_manifest, verify_manifest
from research.runout_locks.selector import resolve


@unittest.skipUnless(os.environ.get("POKER_EVAL_SOLVER_LIBRARY"), "native library not supplied")
class NativeTransactionTests(unittest.TestCase):
    def setUp(self):
        self.snapshot, self.selection = fixture(3)
        self.store = NativeLockStore(os.environ["POKER_EVAL_SOLVER_LIBRARY"], self.snapshot, allow_synthetic=True)
        self.addCleanup(self.store.close)
        d = self.snapshot.decisions[0]
        self.single = replace(self.selection, mode="single", runouts=((d.turn, d.river),))
        self.node = NodePolicy("synthetic/v1", {d.infoset: PartialNode({"fold": .25}, "uniform_unfixed")})

    def test_receipt_idempotence_and_preservation(self):
        resolution = resolve(self.snapshot, self.single)
        receipt = self.store.apply(self.single, self.node)
        manifest = audit_manifest(resolution, receipt)
        self.assertTrue(verify_manifest(manifest))
        with self.assertRaisesRegex(ValueError, "projection_weights_digest"):
            audit_manifest(resolution, dict(receipt, projection_weights_digest="changed"))
        self.assertEqual(manifest["counts"]["applied_locks"], len(resolution["rows"]))
        before = self.store.native_locks()
        self.assertTrue(before)
        self.assertEqual(self.store.apply(self.single, self.node)["applied_combos"], 0)
        d = self.snapshot.decisions[1]
        second = replace(self.selection, mode="single", runouts=((d.turn, d.river),))
        self.store.apply(second, NodePolicy("second/v1", {d.infoset: PartialNode({"fold": .5}, "uniform_unfixed")}))
        for key, values in before.items():
            self.assertEqual(self.store.native_locks()[key], values)
        with self.assertRaises(LockConflict):
            self.store.apply(self.single, NodePolicy("conflict", {
                next(iter(self.node.nodes)): PartialNode({"fold": .75}, "uniform_unfixed")
            }))

    def test_cancel_and_unsupported_leave_store_unchanged(self):
        with self.assertRaises(TransactionCancelled):
            self.store.apply(self.single, self.node, cancel=lambda: True)
        with self.assertRaises(UnsupportedPolicy):
            self.store.apply(self.single, AggregateConstraint("observed"))
        with self.assertRaises(UnsupportedPolicy):
            self.store.apply(self.single, self.node, target="live_cfr")
        self.assertEqual(self.store.native_locks(), {})

    def test_pinned_replay_checks_identity_before_publication(self):
        receipt = self.store.apply(self.single, self.node)
        with NativeLockStore(os.environ["POKER_EVAL_SOLVER_LIBRARY"], self.snapshot,
                             allow_synthetic=True) as fresh:
            for field in ("schema", "backend", "request_digest", "resolved_digest", "projection_weights_digest",
                          "policy_digest", "policy_identity"):
                bad = dict(receipt, **{field: "changed"})
                with self.assertRaises(StaleStore):
                    fresh.apply(self.single, self.node, expected_receipt=bad)
                self.assertEqual(fresh.native_locks(), {})
            changed_policy = NodePolicy(self.node.identity, {
                next(iter(self.node.nodes)): PartialNode({"fold": .75}, "uniform_unfixed")})
            with self.assertRaises(StaleStore):
                fresh.apply(self.single, changed_policy, expected_receipt=receipt)
            with self.assertRaises(StaleStore):
                fresh.apply(replace(self.single, mode="list"), self.node, expected_receipt=receipt)
            self.assertEqual(fresh.native_locks(), {})
            replay = fresh.apply(self.single, self.node, expected_receipt=receipt)
            self.assertEqual(replay["applied_combos"], receipt["applied_combos"])
            self.assertEqual(fresh.native_locks(), self.store.native_locks())
            self.assertEqual(fresh.apply(self.single, self.node,
                                         expected_receipt=receipt)["applied_combos"], 0)

    def test_pinned_batch_replay_is_order_independent_and_atomic(self):
        other = self.snapshot.decisions[1]
        selection = replace(self.selection, mode="single", runouts=((other.turn, other.river),))
        node = NodePolicy("other/v1", {other.infoset: PartialNode({"fold": .5}, "uniform_unfixed")})
        requests = [(self.single, self.node), (selection, node)]
        receipt = self.store.apply_batch(requests)
        with NativeLockStore(os.environ["POKER_EVAL_SOLVER_LIBRARY"], self.snapshot,
                             allow_synthetic=True) as fresh:
            for field in ("schema", "backend", "entries", "batch_digest"):
                with self.assertRaises(StaleStore):
                    fresh.apply_batch(requests, expected_receipt=dict(receipt, **{field: "changed"}))
                self.assertEqual(fresh.native_locks(), {})
            fresh.apply_batch(list(reversed(requests)), expected_receipt=receipt)
            self.assertEqual(fresh.native_locks(), self.store.native_locks())


if __name__ == "__main__":
    unittest.main()
