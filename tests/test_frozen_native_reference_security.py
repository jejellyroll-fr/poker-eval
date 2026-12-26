"""Audit the hash-bound native runners covered by the Opengrep exception."""
import ast
import hashlib
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESEARCH = ROOT / "research/strategy_generalization"


class FrozenNativeReferenceSecurity(unittest.TestCase):
    def check_runner(self, filename, protocol, section):
        source = (RESEARCH / filename).read_bytes()
        plan = json.loads((RESEARCH / "results" / protocol).read_bytes())[section]
        self.assertEqual(hashlib.sha256(source).hexdigest(), plan["runner_source_sha256"])
        tree = ast.parse(source)
        calls = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess"
        ]
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].func.attr, "run")
        self.assertTrue(any(keyword.arg == "shell" and isinstance(keyword.value, ast.Constant)
                            and keyword.value.value is False for keyword in calls[0].keywords))
        commands = [
            node.value for node in ast.walk(tree)
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.List)
            and any(isinstance(target, ast.Name) and target.id == "command" for target in node.targets)
        ]
        self.assertEqual(len(commands), 1)
        first = commands[0].elts[0]
        self.assertIsInstance(first, ast.Call)
        self.assertIsInstance(first.func, ast.Name)
        self.assertEqual(first.func.id, "str")
        self.assertIsInstance(first.args[0], ast.Name)
        self.assertIn(first.args[0].id, ("lane", "LANE"))

    def test_v2_runner(self):
        self.check_runner(
            "run_prospective_economic_v2_reference_generation.py",
            "prospective-economic-v2-reference-generation-r1.json",
            "reference_generation",
        )

    def test_v3_runner_when_present(self):
        if (RESEARCH / "run_prospective_economic_v3_references.py").exists():
            self.check_runner(
                "run_prospective_economic_v3_references.py",
                "prospective-economic-factorial-protocol-v3.json",
                "native_solver_reference",
            )


if __name__ == "__main__":
    unittest.main()
