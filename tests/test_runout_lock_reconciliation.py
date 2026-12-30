from dataclasses import replace
import unittest

from research.runout_locks.benchmark import fixture
from research.runout_locks.selector import DECK, resolve
from research.runout_strategy_reports.lock_reconciliation import (
    WEIGHT_DEFINITION, _card_index, reconcile_paired,
)
from research.runout_strategy_reports.paired import DecisionKey, Evidence, Study


class LockReconciliationTests(unittest.TestCase):
    def setUp(self):
        snapshot, selection = fixture(limit=2)
        self.baseline_snapshot = replace(snapshot, weight_definition=WEIGHT_DEFINITION)
        self.scenario_snapshot = replace(
            self.baseline_snapshot, strategy_digest="sha256:" + "4" * 64,
            baseline_digest=snapshot.strategy_digest, generation=snapshot.generation + 1,
            decisions=tuple(replace(d, combos=tuple(replace(c, weight=c.weight / 2)
                            for c in d.combos)) for d in snapshot.decisions),
        )
        self.selection = replace(selection, mode="list", runouts=tuple(
            (d.turn, d.river) for d in snapshot.decisions))
        self.seats = {"BB": 0, "BTN": 1}
        rows = []
        for d in snapshot.decisions:
            key = DecisionKey(tuple((self.seats[a.seat], a.id) for a in d.history),
                              self.seats[d.actor], tuple(map(_card_index, (
                                  *snapshot.flop, d.turn, d.river))),
                              tuple(a.id for a in d.actions))
            rows.append(Evidence(key, 1, sum(c.weight for c in d.combos), 1,
                                 (.4, .6, 0)))
        self.keys = [r.key for r in rows]
        self.base = Study(snapshot.tree_digest, snapshot.strategy_digest, snapshot.game,
                          "chips", "average_policy", tuple(rows))
        self.scenario = replace(self.base, generation=self.scenario_snapshot.strategy_digest,
                                rows=tuple(replace(r, reach=r.reach / 2) for r in rows))

    def report(self, **kwargs):
        return reconcile_paired(self.base, self.scenario, self.keys, self.baseline_snapshot,
                                self.scenario_snapshot, self.selection, self.seats, **kwargs)

    def test_complete_and_partial_projection(self):
        report = self.report(complete_keys=self.keys[:1])
        self.assertFalse(report["live_enforcement_verified"])
        self.assertEqual(report["decisions"][0]["baseline"]["status"], "matched")
        for row in report["decisions"]:
            self.assertAlmostEqual(row["scenario"]["proposed_lock_exposure"],
                                   row["baseline"]["proposed_lock_exposure"] / 2)
        self.assertIn("incomplete_projection", {
            row["scenario"]["status"] for row in report["decisions"]})

    def test_mismatch_and_identity_rejected(self):
        changed = replace(self.scenario.rows[0], bet_probability=.5)
        self.scenario = replace(self.scenario, rows=(changed, *self.scenario.rows[1:]))
        with self.assertRaisesRegex(ValueError, "exposure differ"):
            self.report(complete_keys=self.keys)
        self.scenario = replace(self.scenario, generation="stale")
        with self.assertRaisesRegex(ValueError, "identities differ"):
            self.report()

    def test_weight_contract_and_receipt(self):
        self.scenario_snapshot = replace(self.scenario_snapshot, weight_definition="conditional_reach")
        with self.assertRaisesRegex(ValueError, "exact-bet"):
            self.report()
        self.scenario_snapshot = replace(self.scenario_snapshot, weight_definition=WEIGHT_DEFINITION)
        with self.assertRaisesRegex(ValueError, "transaction"):
            self.report(receipt={"schema": "wrong"})
        resolution = resolve(self.baseline_snapshot, self.selection)
        receipt = {
            "schema": "pe-runout-lock-transaction/v1", "backend": "detached-test",
            "request_digest": resolution["request_digest"],
            "resolved_digest": resolution["resolved_digest"],
            "policy_digest": "synthetic-policy", "policy_identity": "test",
            "revision": 1, "applied_infosets": resolution["counts"]["infosets"],
            "applied_combos": resolution["counts"]["combos"], "live_cfr": False,
        }
        report = self.report(receipt=receipt)
        self.assertFalse(report["live_enforcement_verified"])
        self.assertFalse(report["selector_manifest"]["transaction"]["live_cfr"])

    def test_selection_outside_report_is_separate(self):
        report = reconcile_paired(self.base, self.scenario, self.keys[:1], self.baseline_snapshot,
                                  self.scenario_snapshot, self.selection, self.seats,
                                  complete_keys=self.keys[:1])
        totals = report["projection_totals"]["baseline"]
        self.assertGreater(totals["proposed_mass_outside_report_selection"], 0)
        self.assertAlmostEqual(totals["proposed_projection_mass"],
                               report["decisions"][0]["baseline"]["proposed_lock_exposure"] +
                               totals["proposed_mass_outside_report_selection"])

    def test_changed_holding_identity_rejected(self):
        decision = self.scenario_snapshot.decisions[0]
        combo = decision.combos[0]
        blocked = set(self.scenario_snapshot.flop + (decision.turn, decision.river) + combo.cards)
        spare = next(card for card in DECK if card not in blocked)
        changed = replace(combo, cards=(spare, *combo.cards[1:]))
        decision = replace(decision, combos=(changed, *decision.combos[1:]))
        self.scenario_snapshot = replace(
            self.scenario_snapshot, decisions=(decision, *self.scenario_snapshot.decisions[1:]))
        with self.assertRaisesRegex(ValueError, "holding or action identities"):
            self.report()


if __name__ == "__main__":
    unittest.main()
