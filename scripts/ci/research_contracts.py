#!/usr/bin/env python3
"""Run the bounded, dependency-light research contract inventory in CI."""
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SUITES = (
    "test_prospective_economic_protocol",
    "test_prospective_economic_factorial_v3",
    "test_prospective_economic_v21_design",
    "test_prospective_economic_v2_development_launch_security",
    "test_prospective_economic_v2_process_security",
    "test_hybrid_minimax_oracle_input_integrity",
    "test_hybrid_minimax_oracle_strict_json",
    "test_expanded_minimax_matrix_binding",
    "test_mixed_minimax_regret_rejections",
    "test_hybrid_minimax_oracle_revision_binding",
    "test_hybrid_minimax_oracle_registry_provenance",
    "test_hybrid_policy_discovery",
    "test_certify_hybrid_policy_discovery",
    "test_mixed_minimax_regret",
    "test_v21_combo_profile_rows_rejections",
    "test_v21_development_policy_composer",
)


def verify_inventory(junit_path, suites=SUITES):
    """Reject missing or skipped modules even if pytest exits successfully."""
    if not suites or len(set(suites)) != len(suites):
        raise ValueError("empty or duplicate suite inventory")
    root = ET.parse(junit_path).getroot()
    counts = dict.fromkeys(suites, 0)
    for case in root.iter("testcase"):
        parts = case.get("classname", "").split(".")
        matches = [suite for suite in suites if suite in parts]
        if len(matches) != 1:
            raise ValueError("unrecognized or ambiguous test module")
        if any(case.find(tag) is not None for tag in ("skipped", "failure", "error")):
            raise ValueError("skipped or failed test in " + matches[0])
        counts[matches[0]] += 1
    if not all(counts.values()):
        raise ValueError("missing executed modules: " + ", ".join(k for k, v in counts.items() if not v))
    return counts


def main():
    paths = [ROOT / "tests" / (suite + ".py") for suite in SUITES]
    if len(set(paths)) != len(paths) or not all(path.is_file() for path in paths):
        raise SystemExit("research contract inventory contains duplicate or missing files")
    with tempfile.TemporaryDirectory(prefix="research-contracts-") as directory:
        junit = Path(directory) / "results.xml"
        result = subprocess.run([sys.executable, "-m", "pytest", "-q", "--junitxml", str(junit),
                                 *map(str, paths)], cwd=ROOT, check=False)
        if result.returncode:
            return result.returncode
        try:
            counts = verify_inventory(junit)
        except (OSError, ET.ParseError, ValueError) as error:
            print("Research contract inventory failed:", error, file=sys.stderr)
            return 1
        for suite, count in counts.items():
            print(f"{suite}: {count} executed cases")
    return 0


if __name__ == "__main__":
    sys.exit(main())
