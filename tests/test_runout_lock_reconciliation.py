from dataclasses import replace
import unittest

from research.runout_locks.benchmark import fixture
from research.runout_locks.selector import DECK, resolve
from research.runout_strategy_reports.lock_reconciliation import (
    WEIGHT_DEFINITION, _card_index, board_to_modern, reconcile_paired,
)
from research.runout_strategy_reports.paired import DecisionKey, Evidence, Study, paired_report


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
        with self.assertRaisesRegex(ValueError, "exposure"):
            self.report(complete_keys=self.keys)
        self.scenario = replace(self.scenario, generation="stale")
        with self.assertRaisesRegex(ValueError, "identities differ"):
            self.report()

    def test_board_encoding_and_order(self):
        # StdDeck uses hearts, diamonds, clubs, spades. Modern uses clubs first.
        self.assertEqual(board_to_modern((0, 13, 26, 39), "stddeck"), (26, 13, 0, 39))
        self.assertEqual(board_to_modern((0, 13, 26, 39), "clubs_first"), (0, 13, 26, 39))
        with self.assertRaises(ValueError):
            board_to_modern((52,), "stddeck")
        modern = self.report()
        reversed_report = reconcile_paired(self.base, self.scenario, self.keys[::-1],
            self.baseline_snapshot, self.scenario_snapshot, self.selection, self.seats)
        self.assertEqual(modern, reversed_report)
        # Convert canonical indices to StdDeck independently, then join back.
        def std(key):
            mapping = (26, 13, 0, 39)
            return replace(key, board=tuple(c % 13 + mapping[c // 13] for c in key.board))
        base = replace(self.base, rows=tuple(replace(r, key=std(r.key)) for r in self.base.rows))
        scenario = replace(self.scenario, rows=tuple(replace(r, key=std(r.key)) for r in self.scenario.rows))
        converted = reconcile_paired(base, scenario, list(map(std, self.keys)),
            self.baseline_snapshot, self.scenario_snapshot, self.selection, self.seats,
            board_encoding="stddeck")
        self.assertEqual(modern, converted)

    def test_partial_upper_bound_missing_and_zero(self):
        row = self.scenario.rows[0]
        self.scenario = replace(self.scenario, rows=(replace(row, reach=row.reach / 2),
                                                     *self.scenario.rows[1:]))
        with self.assertRaisesRegex(ValueError, "exceeds"):
            self.report()
        self.scenario = replace(self.scenario, rows=(replace(row, reach=row.reach * 2),
                                                     *self.scenario.rows[1:]))
        self.report()  # A partial projection may be smaller than the paired total.
        extra = replace(self.keys[0], actor=1)
        self.base = replace(self.base, rows=(*self.base.rows, replace(self.base.rows[0], key=extra)))
        self.scenario = replace(self.scenario, rows=(*self.scenario.rows,
                                                      replace(self.scenario.rows[0], key=extra)))
        self.keys.append(extra)
        result = self.report()
        missing = next(r for r in result["decisions"] if r["key"] == extra)
        self.assertIsNone(missing["baseline"]["projected_exposure"])

    def test_supplied_zero_is_distinct_from_missing(self):
        d = self.scenario_snapshot.decisions[0]
        zero = replace(d, combos=tuple(replace(c, weight=0) for c in d.combos))
        self.scenario_snapshot = replace(self.scenario_snapshot,
            decisions=(zero, *self.scenario_snapshot.decisions[1:]))
        self.scenario = replace(self.scenario, rows=(replace(self.scenario.rows[0], reach=0),
                                                     *self.scenario.rows[1:]))
        result = self.report(complete_keys=self.keys[:1])
        self.assertEqual(result["decisions"][0]["scenario"]["projected_exposure"], 0)
        self.assertEqual(result["decisions"][0]["scenario"]["status"], "matched")

    def test_zero_and_tiny_mass_do_not_match(self):
        row = self.scenario.rows[0]
        self.scenario = replace(self.scenario, rows=(replace(row, reach=0), *self.scenario.rows[1:]))
        with self.assertRaisesRegex(ValueError, "exceeds"):
            self.report()
        from research.runout_strategy_reports.lock_reconciliation import _same_mass
        self.assertFalse(_same_mass(0, 5e-11))
        self.assertFalse(_same_mass(1e-12, 2e-12))
        self.assertTrue(_same_mass(1e-12, 1e-12 * (1 + 1e-10)))

    def test_fold_pooling_tracks_composition(self):
        a, b = self.base.rows[:2]
        a = replace(a, chance=1, reach=0.2, bet_probability=1, frequencies=(.4, .6, 0))
        b = replace(b, chance=1, reach=0.8, bet_probability=1, frequencies=(.9, .1, 0))
        base = replace(self.base, rows=(a, b))
        scenario = replace(self.scenario, rows=(replace(a, reach=.5), replace(b, reach=.5)))
        result = paired_report(base, scenario, [a.key, b.key])
        self.assertAlmostEqual(result["baseline"]["frequencies"][0], .8)
        self.assertAlmostEqual(result["scenario"]["frequencies"][0], .65)

    def test_tiny_complete_mismatch(self):
        rows = list(self.base.rows)
        rows[0] = replace(rows[0], reach=rows[0].reach * (1 - 1e-5))
        self.base = replace(self.base, rows=tuple(rows))
        with self.assertRaisesRegex(ValueError, "exceeds"):
            self.report(complete_keys=self.keys)

    def test_weight_contract_and_receipt(self):
        self.scenario_snapshot = replace(self.scenario_snapshot, weight_definition="conditional_reach")
        with self.assertRaisesRegex(ValueError, "exact-bet"):
            self.report()
        self.scenario_snapshot = replace(self.scenario_snapshot, weight_definition=WEIGHT_DEFINITION)
        with self.assertRaisesRegex(ValueError, "transaction"):
            self.report(receipt={"schema": "wrong"})
        resolution = resolve(self.baseline_snapshot, self.selection)
        receipt = {
            "schema": "pe-runout-lock-transaction/v1", "backend": "pe-storage-f64-detached/v1",
            "request_digest": resolution["request_digest"],
            "resolved_digest": resolution["resolved_digest"],
            "policy_digest": "sha256:" + "a" * 64, "policy_identity": "test",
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
