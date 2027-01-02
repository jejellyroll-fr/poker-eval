from copy import deepcopy
from dataclasses import replace
import os
import unittest

from research.runout_locks.benchmark import fixture
from research.runout_locks.locks import NodePolicy, PartialNode, NativeLockStore
from research.runout_locks.manifest import audit_batch, verify_manifest
from research.runout_locks.selector import resolve
from research.strategic_constraints.analysis_contract import canonical_digest


class BatchAuditTests(unittest.TestCase):
    def setUp(self):
        self.snapshot, selection = fixture(2)
        self.requests = []
        for d in self.snapshot.decisions:
            s = replace(selection, mode="single", runouts=((d.turn, d.river),))
            p = NodePolicy(d.infoset, {d.infoset: PartialNode({"fold": .5}, "uniform_unfixed")})
            self.requests.append((s, p))
        self.requests.append(self.requests[0])
        self.resolutions = [resolve(self.snapshot, s) for s, _ in self.requests]
        entries = [{**{k: r[k] for k in ("request_digest", "resolved_digest", "projection_weights_digest")},
                    "policy_identity": p.identity, "policy_digest": "sha256:" + "a" * 64}
                   for r, (_, p) in zip(self.resolutions, self.requests)]
        entries.sort(key=canonical_digest)
        self.receipt = {"schema": "pe-runout-lock-batch/v1", "backend": "pe-storage-f64-detached/v1",
                        "entries": entries, "batch_digest": canonical_digest(entries), "revision": 1,
                        "applied_infosets": 2, "applied_combos": 2, "live_cfr": False}

    def test_overlap_order_and_policy_pinning(self):
        result = audit_batch(self.resolutions, self.receipt, expected_entries=self.receipt["entries"])
        self.assertTrue(verify_manifest(result))
        self.assertEqual(result, audit_batch(reversed(self.resolutions), self.receipt))
        with self.assertRaisesRegex(ValueError, "policies differ"):
            audit_batch(self.resolutions, self.receipt, expected_entries=[])
        result["transaction"]["applied_combos"] = 0
        self.assertFalse(verify_manifest(result))

    def test_rejects_mismatched_or_impossible_receipts(self):
        for field, value in (("applied_combos", 5), ("applied_infosets", True),
                             ("revision", 0), ("live_cfr", True), ("batch_digest", "bad"),
                             ("entries", self.receipt["entries"][:-1])):
            with self.subTest(field=field), self.assertRaises(ValueError):
                audit_batch(self.resolutions, dict(self.receipt, **{field: value}))
        changed = deepcopy(self.receipt)
        changed["entries"][0]["policy_digest"] = "bad"
        with self.assertRaises(ValueError):
            audit_batch(self.resolutions, changed)
        changed = deepcopy(self.resolutions)
        changed[0]["strategy_digest"] = "different"
        with self.assertRaisesRegex(ValueError, "source identities"):
            audit_batch(changed, self.receipt)
        changed = deepcopy(self.resolutions)
        changed[0]["projection_weights_digest"] = "sha256:" + "b" * 64
        with self.assertRaisesRegex(ValueError, "source identities"):
            audit_batch(changed, self.receipt)

    def test_rejects_abstaining_noop(self):
        selection = replace(self.requests[0][0], combo_ids=("missing",))
        resolution = resolve(self.snapshot, selection)
        entry = dict(self.receipt["entries"][0])
        entry.update({k: resolution[k] for k in ("request_digest", "resolved_digest", "projection_weights_digest")})
        entries = [entry]
        receipt = dict(self.receipt, entries=entries, batch_digest=canonical_digest(entries),
                       applied_infosets=0, applied_combos=0)
        with self.assertRaisesRegex(ValueError, "abstaining"):
            audit_batch([resolution], receipt)

    def test_ineligible_shared_slot_cannot_be_a_noop(self):
        first, second = self.snapshot.decisions
        snapshot = replace(self.snapshot, decisions=(first, replace(second, infoset=first.infoset)))
        resolution = resolve(snapshot, self.requests[0][0])
        self.assertFalse(resolution["abstention_reasons"])
        self.assertFalse(resolution["detached_native_preview"]["eligible"])
        entry = dict(self.receipt["entries"][0])
        entry.update({k: resolution[k] for k in ("request_digest", "resolved_digest", "projection_weights_digest")})
        entries = [entry]
        receipt = dict(self.receipt, entries=entries, batch_digest=canonical_digest(entries),
                       applied_infosets=0, applied_combos=0)
        with self.assertRaisesRegex(ValueError, "ineligible"):
            audit_batch([resolution], receipt)

    @unittest.skipUnless(os.environ.get("POKER_EVAL_SOLVER_LIBRARY"), "native library not supplied")
    def test_native_batch_receipt_and_replay(self):
        with NativeLockStore(os.environ["POKER_EVAL_SOLVER_LIBRARY"], self.snapshot,
                             allow_synthetic=True) as store:
            receipt = store.apply_batch(self.requests)
            self.assertTrue(verify_manifest(audit_batch(self.resolutions, receipt)))
            replay = store.apply_batch(self.requests, expected_receipt=receipt)
            self.assertEqual(replay["applied_combos"], 0)
            self.assertTrue(verify_manifest(audit_batch(self.resolutions, replay)))


if __name__ == "__main__":
    unittest.main()
