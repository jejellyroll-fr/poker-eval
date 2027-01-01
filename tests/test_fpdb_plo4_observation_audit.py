"""Pinned FPDB aggregate observations remain descriptive and cannot lock a policy."""
import copy
from fractions import Fraction
from hashlib import sha256
import json
import unittest

from research.population_calibration.fpdb_observation_audit import FIXTURE, audit, content_hash


def encoded(document):
    raw = json.dumps(document, sort_keys=True, separators=(",", ":")).encode()
    return raw, sha256(raw).hexdigest()


class FpdbObservationAudit(unittest.TestCase):
    def setUp(self):
        self.raw = FIXTURE.read_bytes()
        self.document = json.loads(self.raw)

    def test_pinned_source_and_refusals(self):
        sidecar = FIXTURE.with_suffix(FIXTURE.suffix + ".sha256").read_text().split()[0]
        self.assertEqual(sha256(self.raw).hexdigest(), sidecar)
        report = audit(self.raw)
        self.assertFalse(report["automatic_policy_export"])
        self.assertEqual(len(report["rows"]), 8)
        for row in report["rows"]:
            self.assertFalse(row["eligible"])
            self.assertIsNone(row["policy"])
            self.assertIsNone(row["calibration_v1"])
            self.assertIn("missing_rake", row["reasons"])
            self.assertIn("table_size_mismatch", row["reasons"])
            self.assertEqual("river_lead" in row["reasons"], row["line"] == "R2")
            self.assertIn("fold", row["group"]["responses"])
        self.assertIsNone(report["populations"]["H"]["window"]["from"])

    def test_same_total_different_texture(self):
        rows = [r for r in audit(self.raw)["rows"] if r["line"] == "R1"]
        rates = {}
        for pop in ("H", "U"):
            groups = sorted((r["group"] for r in rows if r["population"] == pop),
                            key=lambda g: g["texture"])
            rates[pop] = [Fraction(g["folds"], g["decisions"]) for g in groups]
            self.assertEqual(sum(g["folds"] for g in groups), 400)
            self.assertEqual(sum(g["decisions"] for g in groups), 500)
        self.assertEqual(rates, {"H": [Fraction(2, 5), Fraction(9, 10)],
                                 "U": [Fraction(4, 5), Fraction(4, 5)]})
        self.assertEqual([sum(v) / 2 for v in rates.values()], [Fraction(13, 20), Fraction(4, 5)])

    def test_digest_and_count_mutations(self):
        with self.assertRaisesRegex(ValueError, "artifact_digest_mismatch"):
            audit(self.raw + b" ")
        changed = copy.deepcopy(self.document)
        changed["populations"]["H"]["observations"]["groups"][0]["folds"] += 1
        raw, digest = encoded(changed)
        with self.assertRaisesRegex(ValueError, "manifest_digest_mismatch"):
            audit(raw, digest)
        source = changed["populations"]["H"]
        source["manifest"]["content_hash"] = content_hash(source["observations"])
        raw, digest = encoded(changed)
        with self.assertRaisesRegex(ValueError, "denominator_mismatch"):
            audit(raw, digest)

    def test_line_roles_and_suppression(self):
        changed = copy.deepcopy(self.document)
        source = changed["populations"]["H"]
        source["observations"]["scope"]["line_roles"]["R1"]["bettor"] = "BB"
        source["manifest"]["content_hash"] = content_hash(source["observations"])
        raw, digest = encoded(changed)
        with self.assertRaisesRegex(ValueError, "line_role_mismatch"):
            audit(raw, digest)
        source["observations"]["suppression"]["withheld"] = True
        source["manifest"]["content_hash"] = content_hash(source["observations"])
        raw, digest = encoded(changed)
        with self.assertRaisesRegex(ValueError, "suppressed_population"):
            audit(raw, digest)


if __name__ == "__main__":
    unittest.main()
