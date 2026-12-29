import unittest

from ci.license_change_report import build_report, parse_changes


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


if __name__ == "__main__":
    unittest.main()
