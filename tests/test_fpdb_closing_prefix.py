"""Cross-project synthetic FPDB prefix controls for issue 785."""
import copy
import hashlib
import json
import os
import unittest
from fractions import Fraction
from pathlib import Path

from research.plo4_flop_call_ev.fpdb_prefix import (
    project_fpdb_decision, select_fpdb_decision, unique_fields,
)
from research.plo4_flop_call_ev.oracle import evaluate_scenario
from research.plo4_flop_call_ev.prefix_adapter import Refusal, digest, replay, validate_prefix

ROOT = Path(__file__).parent / "fixtures" / "closing_plo4_fpdb_1282"
NATIVE = os.environ.get("PE_PLO4_FLOP_CALL_EV")
EXPECTED_PREFIX = "926d6cdfdef1915094aae853d82f0abba99239d4b853ee8b82c7524ac6223b65"
EXPECTED = {"strong": "-52109/6660", "weak": "9959/111"}


def load(name):
    return json.loads((ROOT / name).read_text())


def independent_scenario(prefix, model):
    live, folded, _, _ = validate_prefix(prefix)
    seats = {row["seat"]: row for row in prefix["seats"]}
    return {
        "input": {"board": prefix["boards"][0], "dead": "", "input_mode": "joint_deals",
                  "live_seat_count": len(live), "actor": 0, "has_folded_seat": bool(folded),
                  "pot": prefix["pot"], "contributions": [seats[s]["total"] for s in live + folded],
                  "big_blind": "1", "legal_actions": ["call", "fold"],
                  "conditioning": "at_node_posterior", "payoff": "high_only", "further_action": 0},
        "joint_deals": [{"live": row["live"], "folded": "".join(row["folded"]), "weight": row["weight"]}
                        for row in model["joint_deals"]],
        "rake": model["rake"],
    }


class FpdbClosingPrefix(unittest.TestCase):
    def setUp(self):
        self.document = load("export.json")
        self.public = self.document["decisions"][0]
        self.prefix = select_fpdb_decision(self.document, self.public["decision_id"])

    def test_pinned_producer_and_projection(self):
        manifest = load("manifest.json")
        self.assertEqual(hashlib.sha256((ROOT / "export.json").read_bytes()).hexdigest(),
                         manifest["sha256"])
        self.assertEqual(self.public["decision_id"], manifest["decision_id"])
        self.assertEqual(digest(self.prefix), EXPECTED_PREFIX)
        live, folded, _, price = validate_prefix(self.prefix)
        self.assertEqual((live, folded, price), (["s2", "s0"], ["s1"], Fraction("20.2")))
        self.assertEqual(self.prefix["pot"], "548/5")
        self.assertEqual(self.prefix["hero_cards"], "AhKhQdJc")

    def test_reject_changed_facts(self):
        cases = []
        p = copy.deepcopy(self.public)
        p["actions"][6]["added_cents"] = 4650
        cases.append(p)
        p = copy.deepcopy(self.public)
        p["seats"][2]["total_cents"] = 0
        cases.append(p)
        p = copy.deepcopy(self.public)
        p["to_call_cents"] += 1
        cases.append(p)
        p = copy.deepcopy(self.public)
        p["pot_after_call_cents"] += 1
        cases.append(p)
        p = copy.deepcopy(self.public)
        p["actions"].pop()
        p["flop_action_index"] -= 1
        cases.append(p)  # BB still has a response.
        p = copy.deepcopy(self.public)
        p["opponent_cards"] = ["AcAdAsKc"]
        cases.append(p)
        p = copy.deepcopy(self.public)
        p["unit"] = "BB"
        cases.append(p)
        for public in cases:
            with self.subTest(public=public), self.assertRaises(Refusal):
                project_fpdb_decision(public)
        duplicate = copy.deepcopy(self.document)
        duplicate["decisions"].append(duplicate["decisions"][0])
        duplicate["coverage"]["exported"] += 1
        duplicate["coverage"]["eligible"] += 1
        with self.assertRaisesRegex(Refusal, "decision_not_unique"):
            select_fpdb_decision(duplicate, self.public["decision_id"])
        with self.assertRaisesRegex(Refusal, "duplicate_fpdb_field"):
            json.loads('{"version":1,"version":2}', object_pairs_hook=unique_fields)

    def test_three_live_projection(self):
        public = copy.deepcopy(self.public)
        public["actions"][-1].update(kind="calls", added_cents=2020, to_cents=4650)
        public["seats"][2].update(eligible=True, street_cents=4650, total_cents=5000,
                                  behind_cents=0)
        public.update(gross_pot_cents=12980, pot_after_call_cents=15000)
        live, folded, _, price = validate_prefix(project_fpdb_decision(public))
        self.assertEqual((live, folded, price), (["s2", "s0", "s1"], [], Fraction("20.2")))

    def test_independent_conditional_ev(self):
        for name, expected in EXPECTED.items():
            with self.subTest(model=name):
                model = load(name + ".json")
                self.assertEqual(model["prefix_sha256"], EXPECTED_PREFIX)
                result = evaluate_scenario(independent_scenario(self.prefix, model))
                self.assertEqual(result["call_ev_bb"], expected)

    @unittest.skipUnless(NATIVE, "set PE_PLO4_FLOP_CALL_EV to the built evaluator")
    def test_native_round_trip(self):
        for name, expected in EXPECTED.items():
            with self.subTest(model=name):
                trace, result = replay(self.prefix, load(name + ".json"), NATIVE)
                self.assertEqual(trace["status"], "ok", trace)
                self.assertAlmostEqual(result["local_result"]["call_ev_bb"],
                                       float(Fraction(expected)), places=10)
                self.assertIsNone(result["strategy_certification"])


if __name__ == "__main__":
    unittest.main()
