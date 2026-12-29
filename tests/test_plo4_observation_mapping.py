from copy import deepcopy
import json
import unittest

from research.population_calibration.plo4_observation_mapping import (
    DEFAULT_PRODUCER, DEFAULT_TARGETS, SYNTHETIC_PRODUCER_DIGEST,
    map_observations, producer_digest,
)
from research.population_calibration.validate_observations import validate_dataset


def load():
    return json.loads(DEFAULT_PRODUCER.read_text()), json.loads(DEFAULT_TARGETS.read_text())


def remap(manifest, targets):
    manifest["sha256"] = producer_digest(manifest)
    return map_observations(manifest, targets, manifest["sha256"])


class ObservationMappingTests(unittest.TestCase):
    def test_round_trip_and_separate_uncertainties(self):
        manifest, targets = load()
        report = map_observations(manifest, targets, SYNTHETIC_PRODUCER_DIGEST)
        self.assertFalse(report["automatic_policy_export"])
        self.assertTrue(all(r["eligible"] for r in report["rows"]))
        for row in report["rows"]:
            self.assertEqual(validate_dataset(row["calibration_v1"])["status"], "valid")
            self.assertEqual(row["source_uncertainty"]["method"], "cluster-bootstrap/v1")
            self.assertEqual(row["calibration_v1"]["uncertainty"]["method"],
                             "wilson-marginal-dirichlet-symmetric-v1")
        # v1 cannot distinguish these boards. The mapping retains both identities.
        a, b = report["rows"]
        self.assertNotEqual(a["target_id"], b["target_id"])
        self.assertNotEqual(a["context"]["river"], b["context"]["river"])
        self.assertEqual(a["calibration_v1"]["observations"][0]["context_sha256"],
                         b["calibration_v1"]["observations"][0]["context_sha256"])

    def test_equal_aggregate_distinct_strata(self):
        manifest, targets = load()
        a = remap(deepcopy(manifest), targets)
        manifest["rows"][0]["counts"] = {"fold": 40, "call": 50, "raise_pot": 10}
        manifest["rows"][1]["counts"] = {"fold": 360, "call": 30, "raise_pot": 10}
        b = remap(manifest, targets)
        def pooled(report):
            return sum(r["counts"]["fold"] for r in report["rows"]) / sum(
                r["facing_bet_count"] for r in report["rows"])
        self.assertEqual(pooled(a), .8)
        self.assertEqual(pooled(b), .8)
        self.assertNotEqual([r["conditional_fold_frequency"] for r in a["rows"]],
                            [r["conditional_fold_frequency"] for r in b["rows"]])

    def test_refusals_and_stale_digest(self):
        manifest, targets = load()
        manifest["rows"][0]["context"]["rake_pct"] = None
        with self.assertRaisesRegex(ValueError, "digest"):
            map_observations(manifest, targets, SYNTHETIC_PRODUCER_DIGEST)
        self.assertEqual(remap(manifest, targets)["rows"][0]["reason"], "missing_economics")
        for change in (
                lambda r: r["counts"].pop("call"),
                lambda r: r.update(response_count=99),
                lambda r: r.update(facing_bet_count=0),
                lambda r: r["context"].update(variant="holdem"),
                lambda r: r["context"]["legal_actions"][2].update(size_bb=None),
                lambda r: r.update(uncertainty=None),
                lambda r: r.update(window={"start_utc": "bad", "end_utc": "bad"})):
            m, t = load()
            change(m["rows"][0])
            row = remap(m, t)["rows"][0]
            self.assertFalse(row["eligible"])
            self.assertIsNone(row["calibration_v1"])

    def test_numeric_equivalent_context_and_malformed_cards(self):
        manifest, targets = load()
        duplicate = deepcopy(manifest["rows"][0])
        duplicate["id"] = "numeric-retry"
        duplicate["context"]["pot_bb"] = float(duplicate["context"]["pot_bb"])
        manifest["rows"].append(duplicate)
        rows = remap(manifest, targets)["rows"]
        self.assertEqual(rows[0]["reason"], "overlapping_window")
        self.assertEqual(rows[-1]["reason"], "overlapping_window")
        manifest, targets = load()
        manifest["rows"][0]["context"]["flop"][0] = ["Ks"]
        rows = remap(manifest, targets)["rows"]
        self.assertEqual(rows[0]["reason"], "invalid_ordered_board")
        self.assertTrue(rows[1]["eligible"])

    def test_overlapping_windows_refused_in_both_orders(self):
        manifest, targets = load()
        duplicate = deepcopy(manifest["rows"][0])
        duplicate["id"] = "retry"
        manifest["rows"].append(duplicate)
        for reverse in (False, True):
            if reverse:
                manifest["rows"].reverse()
            rows = remap(manifest, targets)["rows"]
            rejected = {r["row_id"] for r in rows if r["reason"] == "overlapping_window"}
            self.assertEqual(rejected, {"texture-0", "retry"})


if __name__ == "__main__":
    unittest.main()
