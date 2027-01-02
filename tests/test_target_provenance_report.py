import unittest

from ci.target_provenance_report import target_report


class TargetProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.graph = {"schema_version": 1, "targets": [
            {"name": "app", "type": "EXECUTABLE", "dependencies": ["lib", "runtime"],
             "sources": [{"path": "app.c"}]},
            {"name": "lib", "type": "STATIC_LIBRARY", "dependencies": ["core"],
             "sources": [{"path": "lib.c"}, {"path": "shared.h"}]},
            {"name": "core", "type": "STATIC_LIBRARY", "dependencies": ["lib", "system"],
             "sources": [{"path": "shared.h"}, {"path": "$BUILD/table.c", "generated": True}]},
        ]}
        self.inventory = {"schema_version": 1, "tracked_files": [
            {"path": "app.c", "review_status": "reviewed", "license_expression": "MIT"},
            {"path": "lib.c", "review_status": "unreviewed", "license_expression": None,
             "owner": "maintainers", "remediation": "check history"},
            {"path": "shared.h", "review_status": "unreviewed"},
        ]}

    def test_transitive_sources_cycles_and_unknown_edges(self):
        result = target_report(self.graph, self.inventory, ["app"])["targets"]["app"]
        self.assertEqual(result["source_status_counts"], {
            "reviewed": 1, "unreviewed": 2, "generated_or_external_unmapped": 1})
        self.assertEqual(result["unresolved_edges"], [
            {"from": "app", "to": "runtime"}, {"from": "core", "to": "system"}])
        targets = {row["name"]: row for row in result["targets"]}
        self.assertEqual(targets["core"]["dependency_path"], ("app", "lib", "core"))
        sources = {row["path"]: row for row in result["sources"]}
        self.assertEqual(sources["shared.h"]["targets"], ["core", "lib"])
        self.assertIsNone(sources["lib.c"]["license_expression"])
        self.assertEqual(sources["app.c"]["license_expression"], "MIT")
        self.assertEqual(sources["lib.c"]["remediation"], "check history")

    def test_missing_inventory_and_invalid_inputs(self):
        self.inventory["tracked_files"].pop()
        result = target_report(self.graph, self.inventory, ["app"])["targets"]["app"]
        self.assertEqual(result["source_status_counts"]["not_in_inventory"], 1)
        with self.assertRaises(ValueError):
            target_report(self.graph, self.inventory, ["missing"])
        self.graph["targets"].append(self.graph["targets"][0])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            target_report(self.graph, self.inventory, ["app"])

    def test_output_is_independent_of_input_order(self):
        first = target_report(self.graph, self.inventory, ["app", "lib"])
        self.graph["targets"].reverse()
        self.inventory["tracked_files"].reverse()
        self.assertEqual(first, target_report(self.graph, self.inventory, ["lib", "app"]))


if __name__ == "__main__":
    unittest.main()
