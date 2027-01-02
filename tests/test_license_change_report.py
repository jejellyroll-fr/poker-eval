import unittest

from ci.license_change_report import build_report, parse_changes, parse_tree


class LicenseChangeReportTests(unittest.TestCase):
    def test_nul_delimited_paths_and_deletions(self):
        changes = parse_changes(b"A\0src/new file.c\0M\0src/old.c\0D\0old notice\0")
        manifest = {"schema_version": 1, "tracked_files": [
            {"path": "src/old.c", "review_status": "reviewed"}]}
        report = build_report("base", "head", changes, manifest)
        self.assertEqual(report["counts"], {
            "removed_check_distribution_notices": 1,
            "unrecorded_needs_provenance": 1, "changed_needs_review": 1})
        self.assertFalse(report["license_or_rights_inferred"])
        changed = next(row for row in report["changes"] if row["path"] == "src/old.c")
        self.assertEqual(changed["disposition"], "changed_needs_review")

    def test_duplicate_inventory_paths_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            build_report("base", "head", [], {"schema_version": 1, "tracked_files": [
                {"path": "a"}, {"path": "a"}]})

    def test_malformed_git_output_rejected(self):
        for raw in (b"A\0file", b"R100\0old\0new\0", b"M\0\0"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_changes(raw)

    def test_exact_blob_evidence_and_possible_copy(self):
        oid = "a" * 40
        blob = {"mode": "100644", "type": "blob", "object_id": oid}
        tree = parse_tree(f"100644 blob {oid}\told name\0".encode())
        self.assertEqual(tree["old name"], blob)
        report = build_report("base", "head", [("A", "new name"), ("D", "old name")],
                              {"schema_version": 1, "tracked_files": []}, tree, {"new name": blob})
        added, removed = report["changes"]
        self.assertEqual(added["identical_base_blob_paths"], ["old name"])
        self.assertIsNone(added["before"])
        self.assertEqual(removed["before"], blob)
        self.assertIsNone(removed["after"])
        self.assertFalse(report["license_or_rights_inferred"])
        with self.assertRaisesRegex(ValueError, "disagrees"):
            build_report("base", "head", [("M", "old name")],
                         {"schema_version": 1, "tracked_files": []}, tree, tree)

    def test_invalid_tree_entries(self):
        oid = "a" * 40
        for raw in (b"bad\0", b"100644 blob invalid\tfile\0",
                    f"100644 blob {oid}\tfile\0".encode() * 2):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_tree(raw)


if __name__ == "__main__":
    unittest.main()
