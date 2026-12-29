"""Synthetic offline contract tests for the closing PLO4 prefix adapter."""
import copy
import json
import os
import unittest
from fractions import Fraction
from pathlib import Path

from research.plo4_flop_call_ev.oracle import evaluate_scenario
from research.plo4_flop_call_ev.prefix_adapter import (
    Refusal, command, digest, project_prefix, replay, validate_prefix,
)
from research.plo4_flop_call_ev.synthetic_prefix import fixtures, synthetic_hand

ROOT = Path(__file__).parent / "fixtures"
PINNED = ROOT / "closing_plo4_prefix_v1"
REFERENCE = ROOT / "plo4_flop_call_ev_v1.json"
NATIVE = os.environ.get("PE_PLO4_FLOP_CALL_EV")


def load(name):
    return json.loads((PINNED / name).read_text())


class ClosingPrefixTests(unittest.TestCase):
    def setUp(self):
        self.prefix = load("prefix_folded.json")
        self.model = load("model_row1.json")

    def test_pinned_files_and_digest(self):
        for name, value in fixtures().items():
            self.assertEqual((PINNED / name).read_text(),
                             json.dumps(value, indent=2, sort_keys=True) + "\n")
        self.assertEqual(digest(self.prefix),
                         "1f906224151c956b2e03a5d0d58436014bdadbba80e56fd6be5778b0bbe88f95")
        live, folded, street, price = validate_prefix(self.prefix)
        self.assertEqual((live, folded, price), (["s2", "s0"], ["s1"], Fraction("20.2")))
        self.assertEqual(street["s1"], Fraction("26.3"))

    def test_evaluator_receives_total_contributions(self):
        args, _ = command(self.prefix, self.model, "unused")
        self.assertEqual([float(x) for x in args[args.index("--contributions") + 1].split(",")], [29.8, 50, 29.8])

    def test_projection_ignores_response_future_and_private_fields(self):
        for bb in ("fold", "call"):
            expected = project_prefix(synthetic_hand(bb), 5)
            changed = synthetic_hand(bb, hero_action="call", river="Ah")
            changed["future"] = {"river": "Ah", "opponent_cards": "AsAdAcAh",
                                 "payout": "999", "rake": "42"}
            changed["starting_seats"][0]["private_name"] = "never exported"
            changed["actions"][0]["private_tag"] = "never exported"
            self.assertEqual(project_prefix(changed, 5), expected)
            self.assertEqual(digest(project_prefix(changed, 5)), digest(expected))

    def test_rejection_matrix(self):
        cases = []
        p = load("prefix_pending.json")
        cases.append((p, "pending_response"))
        for key, value, reason in [
            ("schema", "other/v2", "unsupported_prefix_schema"),
            ("boards", ["Ks9d6d", "Ks9d6d"], "multiple_boards"),
            ("eligible_pots", 2, "unequal_eligible_pots"),
            ("pending", ["s1", "s2"], "pending_response"),
        ]:
            p = copy.deepcopy(self.prefix)
            p[key] = value
            cases.append((p, reason))
        p = copy.deepcopy(self.prefix)
        p["actions"][3]["added"] = "46.5"
        cases.append((p, "amount_to_mismatch"))
        p = copy.deepcopy(self.prefix)
        p["preflop_actions"][3]["added"] = "3.5"
        cases.append((p, "preflop_amount_mismatch"))
        p = copy.deepcopy(self.prefix)
        p["seats"][1]["street"] = "0"
        cases.append((p, "street_contribution_mismatch"))
        p = copy.deepcopy(self.prefix)
        p["seats"][0]["starting_stack"] = "60"
        p["seats"][0]["remaining"] = "10"
        cases.append((p, "live_raise"))
        for p, reason in cases:
            with self.subTest(reason=reason), self.assertRaisesRegex(Refusal, reason):
                validate_prefix(p)

    def test_model_rejections(self):
        for key, value, reason in [
            ("prefix_sha256", "0" * 64, "prefix_digest_mismatch"),
            ("conditioning", "unknown", "missing_conditioning"),
            ("units", "chips", "incompatible_units"),
            ("payoff", "unknown", "unknown_payoff"),
        ]:
            m = copy.deepcopy(self.model)
            m[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(Refusal, reason):
                command(self.prefix, m, "unused")
        m = copy.deepcopy(self.model)
        m["joint_deals"][0]["folded"] = ["KsJc8sAs"]
        with self.assertRaisesRegex(Refusal, "illegal_card_collision"):
            command(self.prefix, m, "unused")
        p = copy.deepcopy(self.prefix)
        p["pot"] = "109.7"
        trace, result = replay(p, self.model, "unused")
        self.assertEqual((trace["status"], trace["reason"], result),
                         ("abstained", "pot_mismatch", None))
        p = copy.deepcopy(self.prefix)
        p["decision_key"] += "-changed"
        with self.assertRaisesRegex(Refusal, "prefix_digest_mismatch"):
            command(p, self.model, "unused")

    def test_reference_distributions(self):
        reference = {s["id"]: s for s in json.loads(REFERENCE.read_text())["scenarios"]}
        for key, expected in [("folded_bb_row1", "-29/333"),
                              ("folded_bb_row2", "338/1665"),
                              ("three_live_bb_call", "-12028/1665")]:
            with self.subTest(key=key):
                self.assertEqual(evaluate_scenario(reference[key])["call_ev_bb"], expected)
        rows = [load("model_row1.json"), load("model_row2.json")]
        def marginal(model):
            counts = {}
            for deal in model["joint_deals"]:
                hand = deal["folded"][0]
                for i in range(0, len(hand), 2):
                    card = hand[i:i + 2]
                    counts[card] = counts.get(card, Fraction(0)) + Fraction(deal["weight"])
            return counts
        self.assertEqual(marginal(rows[0]), marginal(rows[1]))

    @unittest.skipUnless(NATIVE, "set PE_PLO4_FLOP_CALL_EV to the built evaluator")
    def test_native_round_trip(self):
        for prefix_name, model_name, expected in [
            ("prefix_folded.json", "model_row1.json", "-29/333"),
            ("prefix_folded.json", "model_row2.json", "338/1665"),
            ("prefix_three_live.json", "model_three_live.json", "-12028/1665"),
        ]:
            with self.subTest(model=model_name):
                trace, result = replay(load(prefix_name), load(model_name), NATIVE)
                self.assertEqual(trace["status"], "ok", trace)
                self.assertEqual(result["schema"], "pe-plo4-flop-call-ev/v1")
                self.assertAlmostEqual(result["local_result"]["call_ev_bb"],
                                       float(Fraction(expected)), places=10)
                self.assertTrue(trace["coverage"]["coverage"]["complete"])
                self.assertIsNone(result["strategy_certification"])
        model = self.model
        outputs = []
        for action, river in [("fold", "2h"), ("call", "Ah")]:
            p = project_prefix(synthetic_hand(hero_action=action, river=river), 5)
            outputs.append(replay(p, model, NATIVE))
        self.assertEqual(outputs[0], outputs[1])


if __name__ == "__main__":
    unittest.main()
