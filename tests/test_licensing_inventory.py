import tempfile
import unittest
import json
from pathlib import Path

from ci.licensing_inventory import inventory_drift, load_manifest, unrecorded_dependencies, validate_notice_files


class LicensingInventoryTests(unittest.TestCase):
    def test_stale_and_new_paths_are_reported(self):
        new, stale = inventory_drift({"current.c", "new.c"}, {"current.c", "removed.c"})
        self.assertEqual(new, ["new.c"])
        self.assertEqual(stale, ["removed.c"])

    def test_new_dependency_is_reported_as_unrecorded(self):
        current = [{"name": "Threads"}, {"name": "NewLib"}]
        recorded = [{"name": "Threads"}]
        self.assertEqual(unrecorded_dependencies(current, recorded), ["NewLib"])

    def test_missing_required_notice_is_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("LICENSE", "LICENCE"):
                (root / name).write_text("notice", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "THIRD_PARTY_NOTICES.md"):
                validate_notice_files(root)

    def test_unresolved_records_are_allowed_and_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(
                '{"schema_version":1,"records":[{"id":"unknown",'
                '"paths":["src/**"],"license_expression":null,'
                '"review_status":"incomplete"}]}', encoding="utf-8"
            )
            self.assertEqual(load_manifest(path)["records"][0]["review_status"], "incomplete")

    def test_reviewed_record_requires_license_expression(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(
                '{"schema_version":1,"records":[{"id":"bad",'
                '"paths":["src/a.c"],"license_expression":null,'
                '"review_status":"reviewed"}]}', encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "needs a license expression"):
                load_manifest(path)

    def test_unreviewed_file_cannot_claim_a_license(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(
                '{"schema_version":1,"records":[],"tracked_files":[{"path":"x.c",'
                '"review_status":"unreviewed","license_expression":"BSD-3-Clause"}]}',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "must not assert a license"):
                load_manifest(path)

    def test_tracked_file_without_review_status_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(
                '{"schema_version":1,"records":[],"tracked_files":[{"path":"x.c"}]}',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "needs a path and review_status"):
                load_manifest(path)

    def test_invalid_spdx_license_expression_is_rejected(self):
        from spdx_tools.spdx.parser.parse_anything import parse_file
        from spdx_tools.spdx.validation.document_validator import validate_full_spdx_document
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.spdx.json"
            document = json.loads((Path(__file__).parents[1] / "docs/governance/source-inventory.spdx.json").read_text())
            document["files"][0]["licenseInfoInFiles"] = ["BSD-3-Clause AND NotARealLicense"]
            path.write_text(json.dumps(document), encoding="utf-8")
            parsed = parse_file(str(path))
            errors = validate_full_spdx_document(parsed, "SPDX-2.3")
            self.assertTrue(errors)


if __name__ == "__main__":
    unittest.main()
