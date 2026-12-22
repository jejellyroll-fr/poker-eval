"""Keep #555 numeric documentation in sync with regenerated result JSON."""

import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "research/strategy_generalization/results"


def load_result(name: str) -> dict:
    return json.loads((RESULTS / name).read_text())


class StrategyGeneralizationDocsConsistencyTests(unittest.TestCase):
    def test_corrected_summary_counts_and_values_match_artifacts(self) -> None:
        docs = {
            path: (ROOT / path).read_text()
            for path in (
                "research/strategy_generalization/numerical-correction-report.md",
                "research/strategy_generalization/README.md",
                "research/strategy_generalization/composition-audit.md",
                "docs/cfr/guides/solver_policy_certification.md",
                "docs/cfr/guides/solver_complete_policy_transfer.md",
                "docs/cfr/guides/cross_context_transfer.md",
            )
        }

        row_reports = [load_result(f"solver-profile-rows-plo4-v{v}.json") for v in range(1, 5)]
        rows = [profile for report in row_reports for profile in report["profiles"]]
        self.assertEqual(len(rows), 9)
        self.assertLessEqual(
            max(profile["policy_value_recompute"]["max_abs_difference_chips"] for profile in rows),
            1e-10,
        )
        correction = docs["research/strategy_generalization/numerical-correction-report.md"]
        self.assertIn("all nine profiles", correction)
        self.assertIn("3.552713678800501e-15", correction)

        fit_reports = [load_result(f"solver-policy-certification-plo4-v{v}.json") for v in range(1, 4)]
        fit_profiles = [profile for report in fit_reports for profile in report["profiles"]]
        worse = sum(profile["paired_delta_fitted_minus_source"]["direction"] == "worse" for profile in fit_profiles)
        better = sum(profile["paired_delta_fitted_minus_source"]["direction"] == "better" for profile in fit_profiles)
        self.assertEqual((len(fit_profiles), worse, better), (7, 6, 1))
        fit_doc = docs["docs/cfr/guides/solver_policy_certification.md"]
        self.assertIn("worse than its source in 6 of 7 profiles, better in 1", fit_doc)
        for profile in fit_profiles:
            values = (
                profile["source_profile"]["certificate"]["nashconv_chips"],
                profile["fitted_profile"]["certificate"]["nashconv_chips"],
            )
            for value in values:
                self.assertIn(f"`{value}`", fit_doc)
            delta = profile["paired_delta_fitted_minus_source"]["nash_conv_chips"]
            rendered_delta = f"+{delta}" if delta > 0 else str(delta)
            self.assertIn(f"`{rendered_delta}`", fit_doc)

        complete = load_result("solver-complete-policy-transfer-plo4-v1.json")
        summary = complete["summary"]
        self.assertEqual((summary["experiment_count"], summary["supported_count"], summary["unsupported_count"]), (4, 3, 1))
        self.assertEqual(summary["profiles_where_transferred_is_worse"], 3)
        complete_doc = docs["docs/cfr/guides/solver_complete_policy_transfer.md"]
        self.assertIn("| `v1-profile0-to-v3-profile0`", complete_doc)
        for experiment in complete["experiments"]:
            if experiment["status"] != "supported":
                continue
            value = experiment["transferred_profile"]["certificate"]["nashconv_chips"]
            self.assertIn(f"`{value}`", complete_doc)
            delta = experiment["paired_delta_transferred_minus_source"]["nash_conv_chips"]
            if delta is not None:
                rendered_delta = f"+{delta}" if delta > 0 else str(delta)
                self.assertIn(f"`{rendered_delta}`", complete_doc)

        local = load_result("solver-profile-transfer-plo4-v1.json")["summary"]
        self.assertEqual((local["pair_count"], local["pairs_where_heldout_regret_exceeds_in_domain"]), (12, 10))
        local_doc = docs["docs/cfr/guides/cross_context_transfer.md"]
        self.assertRegex(local_doc, r"ten of\s+twelve pairs")
        for bound in (*local["held_out_local_regret_range"], *local["held_out_signed_ev_delta_range"]):
            self.assertIn(f"`{bound}`", local_doc)


if __name__ == "__main__":
    unittest.main()
