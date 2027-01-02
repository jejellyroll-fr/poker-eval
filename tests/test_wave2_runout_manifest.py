"""Standard-library tests for the ordered-river audit contract."""
import unittest
from dataclasses import replace

from research.runout_locks.benchmark import (
    fixture,
    fixture_digest,
    manual_keys,
    row_keys,
)
from research.runout_locks.manifest import audit_manifest, verify_manifest
from research.runout_locks.selector import resolve
from research.strategic_constraints.analysis_contract import canonical_digest


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.snapshot, self.selection = fixture(12)
        self.resolution = resolve(self.snapshot, self.selection)

    def test_digest_and_order_independent_snapshot(self):
        manifest = audit_manifest(self.resolution)
        reversed_snapshot = replace(self.snapshot, decisions=self.snapshot.decisions[::-1])
        self.assertEqual(manifest, audit_manifest(resolve(reversed_snapshot, self.selection)))
        self.assertTrue(verify_manifest(manifest))
        self.assertFalse(verify_manifest({**manifest, "generation": 99}))
        self.assertEqual(manifest["counts"]["applied_locks"], 0)
        self.assertIsNone(manifest["transaction"])
        self.assertNotEqual(manifest["request_digest"], manifest["resolved_digest"])

    def test_resolution_tampering_is_rejected(self):
        altered = {**self.resolution, "rows": self.resolution["rows"][:-1]}
        with self.assertRaisesRegex(ValueError, "digest"):
            audit_manifest(altered)
        altered_counts = {**self.resolution["counts"], "proposed_locks": 123}
        with self.assertRaisesRegex(ValueError, "counts"):
            audit_manifest({**self.resolution, "counts": altered_counts})

    def test_rehashed_duplicate_or_misbound_occurrences_are_rejected(self):
        rows = self.resolution["rows"]
        self.assertTrue(rows)
        for altered in ([*rows, rows[0]],
                        [{**rows[0], "infoset_key": rows[0]["infoset_key"] + 1}, *rows[1:]]):
            with self.assertRaisesRegex(ValueError, "occurrence"):
                audit_manifest({**self.resolution, "rows": altered,
                                "resolved_digest": canonical_digest(altered)})

    def test_receipt_identity_and_counts(self):
        receipt = {"schema": "pe-runout-lock-transaction/v1",
                   "backend": "pe-storage-f64-detached/v1",
                   "request_digest": self.resolution["request_digest"],
                   "resolved_digest": self.resolution["resolved_digest"],
                   "policy_digest": "sha256:" + "4" * 64, "policy_identity": "test",
                   "revision": 1, "applied_infosets": 2, "applied_combos": 2,
                   "live_cfr": False}
        manifest = audit_manifest(self.resolution, receipt)
        self.assertEqual(manifest["counts"]["applied_locks"], 2)
        self.assertFalse(manifest["transaction"]["live_cfr"])
        self.assertEqual(manifest, audit_manifest(self.resolution, receipt, policy_digest=receipt["policy_digest"]))
        with self.assertRaisesRegex(ValueError, "policy digest"):
            audit_manifest(self.resolution, receipt, policy_digest="sha256:" + "5" * 64)
        with self.assertRaises(ValueError):
            audit_manifest(self.resolution, policy_digest=receipt["policy_digest"])
        for field, value in (("request_digest", "stale"), ("resolved_digest", "stale"),
                             ("applied_combos", 999), ("applied_infosets", 0),
                             ("applied_infosets", 1), ("policy_digest", "unbound"), ("revision", 0),
                             ("policy_identity", ""), ("backend", "unknown"),
                             ("live_cfr", True)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                audit_manifest(self.resolution, {**receipt, field: value})

    def test_unknown_reach_is_not_zero(self):
        unknown = replace(self.snapshot, weight_definition=None)
        self.assertIsNone(audit_manifest(resolve(unknown, self.selection))["mass"]["selected"])
        known = audit_manifest(self.resolution)["mass"]
        self.assertGreater(known["selected"], 0)
        self.assertAlmostEqual(known["selected"] + known["excluded"],
                               sum(c.weight for d in self.snapshot.decisions for c in d.combos))
        coverage = audit_manifest(self.resolution)["coverage"]
        self.assertEqual(coverage["requested_runouts"], 49 * 48)
        self.assertEqual(coverage["projected_runouts"], 12)
        self.assertEqual(coverage["unrepresented_runouts"], 49 * 48 - 12)
        self.assertIsNone(known["unknown"])
        self.assertEqual(coverage["tree_completeness"], "unverified")

    def test_weights_bind_projection_and_fixture(self):
        first = self.snapshot.decisions[0]
        a = first.combos[0]
        b = replace(a, id="second", cards=("7c", "8c", "Tc", "Jc"), weight=0.25)
        first = replace(first, combos=(a, b))
        original_snapshot = replace(self.snapshot, decisions=(first,) + self.snapshot.decisions[1:])
        swapped = replace(first, combos=(replace(a, weight=b.weight), replace(b, weight=a.weight)))
        changed = replace(original_snapshot, decisions=(swapped,) + self.snapshot.decisions[1:])
        original = audit_manifest(resolve(original_snapshot, self.selection))
        updated = audit_manifest(resolve(changed, self.selection))
        self.assertNotEqual(original["projection_weights_digest"], updated["projection_weights_digest"])
        self.assertNotEqual(original["manifest_digest"], updated["manifest_digest"])
        self.assertNotEqual(fixture_digest(original_snapshot, self.selection), fixture_digest(changed, self.selection))

    def test_manual_single_and_batch_agree(self):
        pairs = tuple((d.turn, d.river) for d in self.snapshot.decisions[:4])
        request = replace(self.selection, mode="list", runouts=pairs)
        batch = row_keys(resolve(self.snapshot, request))
        serial = set().union(*(row_keys(resolve(self.snapshot, replace(request, mode="single", runouts=(p,))))
                               for p in pairs))
        self.assertEqual(batch, serial)
        self.assertEqual(batch, manual_keys(self.snapshot, request))

    def test_order_blockers_and_stale_identity(self):
        source = self.snapshot.decisions[0]
        a = replace(source, turn="As", river="Kh", infoset="a")
        b = replace(source, turn="Kh", river="As", infoset="b")
        snapshot = replace(self.snapshot, decisions=(a, b))
        result = resolve(snapshot, self.selection)
        self.assertEqual([(r["turn"], r["river"]) for r in result["rows"]][::len(a.combos)],
                         [("As", "Kh"), ("Kh", "As")])
        blocked = resolve(snapshot, replace(self.selection, dead=("As",)))
        self.assertFalse(blocked["rows"])
        self.assertEqual(blocked["counts"]["legal"], 48 * 47)
        with self.assertRaisesRegex(ValueError, "stale"):
            resolve(snapshot, replace(self.selection, generation=999))

    def test_mixed_bucket_requires_explicit_legal_coverage(self):
        a = replace(self.snapshot.decisions[0], turn="As", river="Kh", bucket="mixed")
        b = replace(a, turn="Kh", river="As", infoset="other")
        snapshot = replace(self.snapshot, decisions=(a, b), complete_buckets=True)
        selection = replace(self.selection, mode="single", runouts=(("As", "Kh"),))
        self.assertEqual(resolve(snapshot, selection)["abstention_reasons"], ["partial_abstract_bucket"])
        self.assertTrue(resolve(snapshot, replace(selection, whole_buckets=True))["rows"])
        blocked = replace(b, turn="2c", river="3c", combos=(a.combos[0],))
        snapshot = replace(snapshot, decisions=(a, blocked))
        result = resolve(snapshot, replace(selection, dead=("2c",), whole_buckets=True))
        self.assertEqual(result["abstention_reasons"], ["blocked_abstract_bucket"])
        self.assertFalse(result["rows"])


if __name__ == "__main__":
    unittest.main()
