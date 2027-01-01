"""Keep the release validation workflows dispatchable on a candidate ref."""

import re
import unittest
from pathlib import Path


WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
REQUIRED_WORKFLOWS = {
    "ci.yml": "CI Pipeline",
    "cmake.yml": "CMake Build",
    "install-test.yml": "Install Test (Matrix)",
    "macos-arm64.yml": "macOS arm64",
}


class ReleaseWorkflowDispatchTests(unittest.TestCase):
    def test_macos_release_check_does_not_upgrade_installed_tools(self):
        source = (WORKFLOWS / "release-check.yml").read_text(encoding="utf-8")
        step = source.split("      - name: Install runtime dependencies and workflow parser\n", 1)[1]
        step = step.split("      - name:", 1)[0]
        for setting in ("HOMEBREW_NO_AUTO_UPDATE", "HOMEBREW_NO_INSTALL_UPGRADE",
                        "HOMEBREW_NO_INSTALLED_DEPENDENTS_CHECK", "HOMEBREW_NO_INSTALL_CLEANUP"):
            self.assertRegex(step, rf"(?m)^          {setting}: \"1\"$")
        self.assertIn("brew install libomp zstd", step)

    def test_candidate_workflows_support_dispatch(self):
        for filename, name in REQUIRED_WORKFLOWS.items():
            with self.subTest(workflow=filename):
                source = (WORKFLOWS / filename).read_text(encoding="utf-8")
                self.assertIn(f"name: {name}\n", source)
                # Only inspect the top-level on mapping, not job conditions.
                events = re.search(r"(?m)^on:\s*\n((?:[ \t].*\n|\n)*)", source)
                self.assertIsNotNone(events)
                triggers = set(re.findall(r"(?m)^  ([a-z_]+):", events.group(1)))
                self.assertTrue({"push", "pull_request", "workflow_dispatch"} <= triggers)


if __name__ == "__main__":
    unittest.main()
