from dataclasses import replace
import unittest

from research.runout_locks.benchmark import fixture
from research.runout_locks.manifest import audit_manifest, verify_manifest
from research.runout_locks.selector import resolve


class AuditPreviewTests(unittest.TestCase):
    def setUp(self):
        snapshot, selection = fixture(2)
        first, second = snapshot.decisions
        self.snapshot = replace(snapshot, decisions=(first, replace(second, infoset=first.infoset)))
        self.selection = replace(selection, mode="single", runouts=((first.turn, first.river),))

    def test_shared_slots_remain_visible_in_audit(self):
        resolution = resolve(self.snapshot, self.selection)
        manifest = audit_manifest(resolution)
        self.assertTrue(verify_manifest(manifest))
        self.assertFalse(manifest["detached_native_preview"]["eligible"])
        self.assertTrue(manifest["detached_native_preview"]["slot_conflicts"])
        self.assertEqual(manifest["mass_scope"], resolution["mass_scope"])
        changed = {**manifest, "detached_native_preview": {"eligible": True}}
        self.assertFalse(verify_manifest(changed))

    def test_ineligible_receipt_is_rejected(self):
        resolution = resolve(self.snapshot, self.selection)
        receipt = {"schema": "pe-runout-lock-transaction/v1", "backend": "pe-storage-f64-detached/v1",
                   "request_digest": resolution["request_digest"],
                   "resolved_digest": resolution["resolved_digest"],
                   "policy_digest": "sha256:" + "a" * 64, "policy_identity": "test", "revision": 1,
                   "applied_infosets": 1, "applied_combos": 1, "live_cfr": False}
        with self.assertRaisesRegex(ValueError, "ineligible"):
            audit_manifest(resolution, receipt)

    def test_bucket_refusal_details_survive_compaction(self):
        first, second = self.snapshot.decisions
        snapshot = replace(self.snapshot, complete_buckets=True, decisions=(
            replace(first, bucket="shared"), replace(second, bucket="shared")))
        resolution = resolve(snapshot, self.selection)
        manifest = audit_manifest(resolution)
        self.assertEqual(manifest["bucket_collision_details"], resolution["bucket_collision_details"])
        self.assertEqual(manifest["bucket_collision_details"][0]["additional_rows"], len(second.combos))
        self.assertFalse(manifest["bucket_collision_details"][0]["accepted"])

    def test_missing_explicit_combo_is_preserved_in_audit(self):
        selection = replace(self.selection, combo_ids=("missing",))
        resolution = resolve(self.snapshot, selection)
        manifest = audit_manifest(resolution)
        self.assertEqual(manifest["unmatched_combo_ids"], ["missing"])
        self.assertEqual(manifest["abstention_reasons"], ["unmatched_combo_ids"])
        self.assertTrue(verify_manifest(manifest))
