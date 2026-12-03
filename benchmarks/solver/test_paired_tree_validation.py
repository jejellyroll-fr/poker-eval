#!/usr/bin/env python3
"""Synthetic controls for the issue #447 paired-tree validator."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import tempfile
import unittest

from paired_tree_validation import validate_manifest_pairs
import run_benchmarks as benchmark_runner


ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"


def make_scenario(directory: Path) -> tuple[dict, Path]:
    manifest = json.loads(
        (FIXTURES / "issue447_paired_cases.json").read_text(encoding="utf-8")
    )
    for case in manifest["cases"]:
        tree_name = Path(case["tree"]).name
        stack = case["effective_stack_bb"]
        tree_kind = "no-lead" if "no_flop_lead" in tree_name else "with-lead"
        name = (
            f"{tree_kind}.tree.json"
            if stack == 20
            else f"{stack}-{tree_kind}.tree.json"
        )
        shutil.copyfile(FIXTURES / tree_name, directory / name)
        case["tree"] = name
    manifest_path = directory / "cases.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return manifest, directory


class PairedTreeValidationTests(unittest.TestCase):
    def test_existing_benchmark_loader_validates_declared_pairs(self) -> None:
        manifest = benchmark_runner.load_manifest(
            FIXTURES / "issue447_paired_cases.json"
        )
        self.assertEqual(len(manifest["paired_tree_controls"]), 3)

    def test_checked_in_pairs_cover_the_declared_stack_sweep(self) -> None:
        manifest = benchmark_runner.load_manifest(
            FIXTURES / "issue447_paired_cases.json"
        )
        results = validate_manifest_pairs(manifest, ROOT)
        self.assertEqual(
            {result["effective_stack_bb"] for result in results}, {20, 30, 40}
        )
        self.assertTrue(all(result["structural_match"] for result in results))
        self.assertEqual(
            {result["id"] for result in results},
            {
                "plo4_co_flop_lead_20bb",
                "plo4_co_flop_lead_30bb",
                "plo4_co_flop_lead_40bb",
            },
        )

    def test_accepts_exactly_one_declared_flop_lead_and_hashes_both_trees(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manifest, root = make_scenario(Path(temporary))
            result = validate_manifest_pairs(manifest, root)[0]
            self.assertTrue(result["structural_match"])
            self.assertEqual(result["new_branch_nodes"], 4)
            self.assertEqual(result["resolved_lead_size"]["value"], 0.5)
            self.assertFalse(result["resolved_lead_size"]["pot_sizing"])
            self.assertEqual(len(result["baseline_tree_sha256"]), 64)
            self.assertEqual(len(result["intervention_tree_sha256"]), 64)

    def test_rejects_wrong_preflop_actor_even_when_both_trees_match(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manifest, root = make_scenario(Path(temporary))
            for filename in ("no-lead.tree.json", "with-lead.tree.json"):
                path = root / filename
                tree = json.loads(path.read_text(encoding="utf-8"))
                node = next(node for node in tree["nodes"] if node["id"] == "btn_iso_node")
                node["player"] = 0
                path.write_text(json.dumps(tree), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "history step 2"):
                validate_manifest_pairs(manifest, root)

    def test_rejects_wrong_lead_actor_and_street_even_when_trees_match(self) -> None:
        for field, value in (("player", 1), ("street", "TURN")):
            with self.subTest(field=field), tempfile.TemporaryDirectory() as temporary:
                manifest, root = make_scenario(Path(temporary))
                for filename in ("no-lead.tree.json", "with-lead.tree.json"):
                    path = root / filename
                    tree = json.loads(path.read_text(encoding="utf-8"))
                    node = next(
                        node for node in tree["nodes"]
                        if node["id"] == "co_flop_after_limp_iso_call"
                    )
                    node[field] = value
                    path.write_text(json.dumps(tree), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "CO player node on the flop"):
                    validate_manifest_pairs(manifest, root)

    def test_rejects_unresolvable_native_lead_size(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manifest, root = make_scenario(Path(temporary))
            for filename in ("no-lead.tree.json", "with-lead.tree.json"):
                path = root / filename
                tree = json.loads(path.read_text(encoding="utf-8"))
                profile = next(
                    profile for profile in tree["betProfiles"]
                    if profile["id"] == "lead_sizes"
                )
                profile["sizes"] = []
                path.write_text(json.dumps(tree), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "outside its bet profile"):
                validate_manifest_pairs(manifest, root)

    def test_rejects_changed_game_settings(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manifest, root = make_scenario(Path(temporary))
            manifest["cases"][1]["rake"] = {"kind": "percent", "rate": 5}
            with self.assertRaisesRegex(ValueError, "frozen field 'rake'"):
                validate_manifest_pairs(manifest, root)

    def test_rejects_matching_but_undeclared_flop_snapshots(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manifest, root = make_scenario(Path(temporary))
            for filename in ("no-lead.tree.json", "with-lead.tree.json"):
                path = root / filename
                tree = json.loads(path.read_text(encoding="utf-8"))
                lead_node = next(
                    node for node in tree["nodes"]
                    if node["id"] == "co_flop_after_limp_iso_call"
                )
                lead_node["snapshot"]["pot"] = 6.0
                path.write_text(json.dumps(tree), encoding="utf-8")
            with self.assertRaisesRegex(
                ValueError, "snapshot does not match declared flop_state"
            ):
                validate_manifest_pairs(manifest, root)

    def test_rejects_changes_to_shared_tree_nodes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manifest, root = make_scenario(Path(temporary))
            path = root / "with-lead.tree.json"
            tree = json.loads(path.read_text(encoding="utf-8"))
            shared_node = next(node for node in tree["nodes"]
                               if node["id"] == "btn_after_check")
            shared_node["snapshot"]["pot"] = 6.0
            path.write_text(json.dumps(tree), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "common node 'btn_after_check' changed"):
                validate_manifest_pairs(manifest, root)

    def test_rejects_changed_preflop_action_size(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manifest, root = make_scenario(Path(temporary))
            path = root / "with-lead.tree.json"
            tree = json.loads(path.read_text(encoding="utf-8"))
            iso_node = next(node for node in tree["nodes"]
                            if node["id"] == "btn_iso_node")
            iso_node["actions"][1]["size_index"] = 1
            path.write_text(json.dumps(tree), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "common node 'btn_iso_node' changed"):
                validate_manifest_pairs(manifest, root)

    def test_rejects_undeclared_action_and_unreachable_added_nodes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manifest, root = make_scenario(Path(temporary))
            path = root / "with-lead.tree.json"
            tree = json.loads(path.read_text(encoding="utf-8"))
            lead_node = next(node for node in tree["nodes"]
                             if node["id"] == "co_flop_after_limp_iso_call")
            lead_node["actions"].append(
                {"type": "fold", "next": "lead_fold"})
            path.write_text(json.dumps(tree), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "add exactly one action"):
                validate_manifest_pairs(manifest, root)

        with tempfile.TemporaryDirectory() as temporary:
            manifest, root = make_scenario(Path(temporary))
            path = root / "with-lead.tree.json"
            tree = json.loads(path.read_text(encoding="utf-8"))
            tree["nodes"].append(
                {"id": "orphan", "type": "terminal", "street": "FLOP",
                 "player": -1, "actions": []})
            path.write_text(json.dumps(tree), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "nodes unreachable from root"):
                validate_manifest_pairs(manifest, root)

    def test_rejects_cycles_in_tree_documents(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manifest, root = make_scenario(Path(temporary))
            path = root / "with-lead.tree.json"
            tree = json.loads(path.read_text(encoding="utf-8"))
            lead_call = next(node for node in tree["nodes"]
                             if node["id"] == "lead_call")
            lead_call["actions"] = [{"type": "call", "next": "co_lead_response"}]
            path.write_text(json.dumps(tree), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "tree contains a cycle"):
                validate_manifest_pairs(manifest, root)

    def test_rejects_tree_path_escape(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manifest, root = make_scenario(Path(temporary))
            manifest["cases"][0]["tree"] = "../outside.json"
            with self.assertRaisesRegex(ValueError, "escapes repository root"):
                validate_manifest_pairs(manifest, root)


if __name__ == "__main__":
    unittest.main()
