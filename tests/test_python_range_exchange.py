"""Contract and synthetic fixtures for the physical-hand exchange."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

import poker_range_exchange as x

FIXTURES = Path(__file__).parent / "fixtures" / "range_exchange"
D = lambda n: "sha256:" + str(n) * 64


def header(variant="holdem", profile=None, strategy=False):
    width, split = x.VARIANTS[variant]
    return {
        "schema": x.SCHEMA, "card_encoding": x.ENCODING,
        "overlap_policy": "reject_v1", "split_rule": split,
        "variant": variant, "short_deck_profile": profile, "private_width": width,
        "source": {"kind": "strategy" if strategy else "manual", "id": "synthetic",
                   "generation": "g1" if strategy else None,
                   "sha256": D(1) if strategy else None},
        "context": {"id": D(2) if strategy else None, "node": "node1" if strategy else None,
                    "action": "call" if strategy else None, "street": "flop",
                    "board": ["6c", "7d", "8h"] if variant == "short_deck" else ["2c", "3d", "4h"],
                    "public_dead": [], "conditional_exclusions": [], "active_conditions": []},
        "coverage": {"kind": "partial", "expected_rows": None},
        "weights": {"kind": "verified_reach" if strategy else "relative_mass",
                    "unit": "probability" if strategy else "relative",
                    "applied_factors": ["reach"] if strategy else [],
                    "multiply_by": ["action_frequency"] if strategy else [],
                    "evidence": {"reach": D(3), "action_frequency": D(4)} if strategy else {}},
    }


def row(cards, weight=1, generation=None, factors=None, state="known"):
    return {"cards": cards, "weight": weight, "generation": generation,
            "state": state, "factors": factors or {}}


def lines(h, *rows):
    return [json.dumps(h), *(json.dumps(r) for r in rows)]


def verify(kind, digest, source, context):
    return digest == {"reach": D(3), "action_frequency": D(4)}[kind] and source["generation"] == "g1" and context["id"] == D(2)


class ExchangeTests(unittest.TestCase):
    def assertCode(self, code, fn, *args, **kwargs):
        with self.assertRaises(x.ExchangeError) as error:
            fn(*args, **kwargs)
        self.assertEqual(error.exception.code, code)

    def test_all_variants_and_profiles_roundtrip(self):
        for variant in x.VARIANTS:
            for profile in x.PROFILES if variant == "short_deck" else (None,):
                with self.subTest(variant=variant, profile=profile):
                    h = header(variant, profile)
                    hand = ["As", "Kd", "Qh", "Jc", "Ts", "9d"][:h["private_width"]]
                    original = lines(h, row(hand, 2))
                    _, a = x.read_exchange(original)
                    _, b = x.read_exchange(lines(h, row(list(reversed(hand)), 2)))
                    self.assertEqual(a, b)
                    self.assertEqual(a[0].effective_weight, 2)
                    self.assertEqual(a, x.read_exchange(original)[1])
                    wire = list(x.encode_exchange(h, [row(list(reversed(hand)), 2)]))
                    self.assertEqual(a, x.read_exchange(wire)[1])

    def test_scale_and_reorder(self):
        h = header()
        a = row(["As", "Kd"], 2)
        b = row(["Qs", "Jd"], 3)
        _, first = x.read_exchange(lines(h, a, b))
        a["weight"] *= 7
        b["weight"] *= 7
        _, second = x.read_exchange(lines(h, b, a))
        self.assertEqual([r.cards for r in first], [r.cards for r in second])
        self.assertEqual([r.effective_weight / 5 for r in first],
                         [r.effective_weight / 35 for r in second])

    def test_blocked_zero_unknown_invalid(self):
        h = header()
        h["context"]["public_dead"] = ["Ac"]
        h["context"]["conditional_exclusions"] = [{"when": "branch1", "cards": ["Ks"]}]
        h["context"]["active_conditions"] = ["branch1"]
        _, r = x.read_exchange(lines(h, row(["Ac", "Kd"]), row(["As", "Ks"]),
                                    row(["Qs", "Jd"], 0), row(["Tc", "9d"], None, state="unknown")))
        self.assertEqual(sorted(v.status for v in r), ["blocked", "blocked", "unknown", "zero"])
        self.assertTrue(all(v.effective_weight is None for v in r if v.status == "blocked"))
        self.assertCode("duplicate_card", x.read_exchange, lines(h, row(["As", "As"])))
        self.assertCode("cards", x.read_exchange, lines(h, row(["As"])))

    def test_version_split_profile_before_rows(self):
        for field, value, code in (("schema", "v2", "version"), ("split_rule", "high_only_v1", "split_rule"),
                                   ("short_deck_profile", "unknown", "profile")):
            h = header("plo5_hi_lo_8")
            h[field] = value
            self.assertCode(code, x.open_exchange, lines(h))
        h = header("short_deck", None)
        self.assertCode("profile", x.open_exchange, lines(h))
        h = header("short_deck", x.PROFILES[0])
        self.assertCode("cards", x.read_exchange, lines(h, row(["2s", "As"])))

    def test_strategy_provenance_and_factors(self):
        h = header("plo5_hi_lo_8", strategy=True)
        a = row(["As", "Kd", "Qh", "Jc", "Ts"], .2, "g1", {"action_frequency": .5})
        self.assertCode("evidence", x.open_exchange, lines(h, a))
        _, result = x.read_exchange(lines(h, a), expected_generation="g1", verify_evidence=verify)
        self.assertAlmostEqual(result[0].effective_weight, .1)
        self.assertCode("generation", x.open_exchange, lines(h), expected_generation="g2", verify_evidence=verify)
        stale = deepcopy(a)
        stale["generation"] = "g2"
        self.assertCode("generation", x.read_exchange, lines(h, stale), verify_evidence=verify)
        h["weights"]["multiply_by"] = ["reach"]
        self.assertCode("double_weight", x.open_exchange, lines(h), verify_evidence=verify)
        h = header("plo5", strategy=True)
        h["weights"] = header()["weights"]
        self.assertCode("evidence", x.open_exchange, lines(h), verify_evidence=verify)
        h = header("plo5", strategy=True)
        h["weights"]["evidence"].pop("reach")
        self.assertCode("evidence", x.open_exchange, lines(h), verify_evidence=verify)

    def test_positive_weight_underflow_is_rejected(self):
        h = header(strategy=True)
        r = row(["As", "Kd"], 1e-300, generation="g1", factors={"action_frequency": 1e-100})
        self.assertCode("weight", x.read_exchange, lines(h, r), verify_evidence=verify)
        r["weight"] = 0
        _, result = x.read_exchange(lines(h, r), verify_evidence=verify)
        self.assertEqual(result[0].status, "zero")

    def test_frequency_is_not_mass(self):
        h = header()
        h["context"]["action"] = "call"
        h["weights"] = {"kind": "action_frequency", "unit": "fraction",
                        "applied_factors": ["action_frequency"], "multiply_by": [],
                        "evidence": {"action_frequency": D(4)}}
        _, rows = x.read_exchange(lines(h, row(["As", "Kd"], .5)), verify_evidence=lambda *args: True)
        self.assertIsNone(rows[0].effective_weight)

    def test_overlap_and_streaming(self):
        h = header()
        a, b = row(["As", "Kd"], 1), row(["Kd", "As"], 3)
        self.assertCode("duplicate_hand", x.read_exchange, lines(h, a, b))
        h["overlap_policy"] = "manual_max_v1"
        self.assertCode("requires_materialization", x.open_exchange, lines(h, a, b))
        _, rows = x.read_exchange(lines(h, a, b))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].effective_weight, 3)
        h["source"]["kind"] = "strategy"
        self.assertCode("identifier", x.read_exchange, lines(h, a, b))
        h = header()
        h["coverage"] = {"kind": "complete", "expected_rows": 2}
        _, stream = x.open_exchange(lines(h, a))
        next(stream)
        self.assertCode("coverage", next, stream)

    def test_bad_json_and_weights(self):
        h = header()
        self.assertCode("duplicate", x.open_exchange, ['{"schema":1,"schema":2}'])
        self.assertCode("weight", x.read_exchange, [json.dumps(h), '{"weight":NaN}'])
        self.assertCode("weight", x.read_exchange, lines(h, row(["As", "Kd"], -1)))
        self.assertCode("weight", x.read_exchange, lines(h, row(["As", "Kd"], True)))

    def test_native_strategy_adapter(self):
        h = header("plo4", strategy=True)
        hashes = dict.fromkeys("canonical_game game_tree frozen_policy ordered_history seat_state pot_commitments_stacks rules payoff rake antes legal_actions range_provenance chance_provenance".split(), D(5))
        hashes["frozen_policy"] = D(4)
        native = {"schema": "pe-strategy-context/v1", "decision_context_hash": D(2),
                  "board_mask": f"0x{sum(1 << i for i in (0+26, 1+13, 2)):016x}",
                  "game_id": 1, "variant_id": 1, "deck_card_count": 52, "street_id": 1,
                  "acting_seat": 0, "seat_count": 2, "board_card_count": 3,
                  "legal_action_count": 2, "hashes": hashes}
        # 2c, 3d, 4h in the native StdDeck encoding.
        binding = {"variant": "plo4", "short_deck_profile": None, "generation": "g1",
                   "source_sha256": D(1), "decision_context": native}
        mask = sum(1 << i for i in (12+39, 11+13, 10, 9+26))
        source = {"schema": "pe-strategy-analysis-row/v1", "hand_mapping": "concrete_mask",
                  "hand_card_count": 4, "weight_kind": "realization_reach",
                  "weight_semantics_status": "exact_traversal_for_supplied_game_and_context_artifacts_verified",
                  "context_identity_status": "component_artifacts_verified", "source_sha256": D(1),
                  "decision_context": native, "weight_provenance_sha256": D(3), "hand_id": f"0x{mask:016x}",
                  "reach_weight": .2, "action_probabilities": [{"action": "call", "probability": .5},
                                                               {"action": "fold", "probability": .5}]}
        _, result = x.read_exchange(x.adapt_strategy_rows(h, [source], native_binding=binding), verify_evidence=verify)
        self.assertAlmostEqual(result[0].effective_weight, .1)
        for key, value in (("hand_mapping", "abstraction_key"), ("weight_kind", "unit_fallback_unverified"),
                           ("source_sha256", D(9)), ("weight_provenance_sha256", D(9))):
            bad = dict(source, **{key: value})
            self.assertCode("adapter", x.read_exchange, x.adapt_strategy_rows(h, [bad], native_binding=binding),
                            verify_evidence=verify)
        bad_mask = dict(source, hand_id="0x0010000000000000")
        self.assertCode("adapter", x.read_exchange, x.adapt_strategy_rows(h, [bad_mask], native_binding=binding),
                        verify_evidence=verify)
        bad_context = dict(native, board_mask="0x0010000000000000")
        bad_board = dict(binding, decision_context=bad_context)
        self.assertCode("adapter", x.read_exchange, x.adapt_strategy_rows(h, [source], native_binding=bad_board),
                        verify_evidence=verify)
        bad_binding = dict(binding, variant="plo5_hi_lo_8")
        self.assertCode("adapter", x.read_exchange, x.adapt_strategy_rows(h, [source], native_binding=bad_binding),
                        verify_evidence=verify)

    def test_preflop_street(self):
        for variant in x.VARIANTS:
            with self.subTest(variant=variant):
                h = header(variant, x.PROFILES[1] if variant == "short_deck" else None)
                h["context"]["street"], h["context"]["board"] = "preflop", []
                hand = ["As", "Kd", "Qh", "Jc", "Ts", "9s"][:x.VARIANTS[variant][0]]
                _, r = x.read_exchange(lines(h, row(hand, 2)))
                self.assertEqual(r[0].effective_weight, 2)
                h["context"]["public_dead"] = ["As"]
                _, r = x.read_exchange(lines(h, row(hand, 2)))
                self.assertEqual(r[0].status, "blocked")
        h = header()
        h["context"]["street"] = "preflop"
        self.assertCode("cards", x.open_exchange, lines(h))
        h["context"]["street"], h["context"]["board"] = "flop", []
        self.assertCode("cards", x.open_exchange, lines(h))
        h["context"]["street"] = "showdown"
        self.assertCode("street", x.open_exchange, lines(h))

    def test_decision_context(self):
        full = {"positions": ["BTN", "BB"], "actor": "BB", "action_line": ["r2.5"],
                "effective_stack": {"amount": 100, "unit": "big_blinds"},
                "rake": {"fraction": 0.05, "cap": {"amount": 3, "unit": "big_blinds"}}}
        h = header()
        self.assertNotIn("decision", x.open_exchange(lines(h))[0])
        for decision in (None, full, dict.fromkeys(full)):
            with self.subTest(decision=decision):
                h = header()
                h["decision"] = deepcopy(decision)
                got, _ = x.read_exchange(lines(h, row(["As", "Kd"])))
                self.assertEqual(got["decision"], decision)
                wire = list(x.encode_exchange(h, [row(["Kd", "As"])]))
                self.assertEqual(json.loads(wire[0]).get("decision"), decision)
        bad = [("positions", ["BTN"], "decision"), ("positions", ["BTN", "BTN"], "duplicate"),
               ("positions", ["/home/me", "BB"], "identifier"), ("actor", "CO", "decision"),
               ("action_line", ["r2.5", ""], "identifier"), ("action_line", "r2.5", "decision"),
               ("effective_stack", {"amount": 0, "unit": "big_blinds"}, "decision"),
               ("effective_stack", {"amount": 100, "unit": "chips"}, "decision"),
               ("effective_stack", {"amount": 100}, "fields"),
               ("rake", {"fraction": 1, "cap": None}, "decision"),
               ("rake", {"fraction": -0.1, "cap": None}, "decision"),
               ("rake", {"fraction": 0.05}, "fields"),
               ("rake", {"fraction": 0.05, "cap": {"amount": -1, "unit": "big_blinds"}}, "decision"),
               ("effective_stack", {"amount": 10**400, "unit": "big_blinds"}, "decision"),
               ("effective_stack", {"amount": True, "unit": "big_blinds"}, "decision"),
               ("rake", {"fraction": 10**400, "cap": None}, "decision"),
               ("rake", {"fraction": 0.05, "cap": {"amount": 10**400, "unit": "big_blinds"}}, "decision")]
        for key, value, code in bad:
            with self.subTest(key=key, value=value):
                h = header()
                h["decision"] = dict(full, **{key: value})
                self.assertCode(code, x.open_exchange, lines(h))
        h = header()
        h["decision"] = dict(full, seat=3)
        self.assertCode("fields", x.open_exchange, lines(h))
        h["decision"] = dict(full)
        del h["decision"]["rake"]
        self.assertCode("fields", x.open_exchange, lines(h))

    def test_advisor_preflop_masses(self):
        # Reach 0.8 and 0.2 with action frequencies 0.25 and 0.5 give masses
        # 0.20 and 0.10 before any normalisation (PreflopAdvisor#428).
        with (FIXTURES / "preflop-decision.jsonl").open() as f:
            h, rows = x.read_exchange(f, expected_generation="g1", verify_evidence=verify)
        self.assertEqual(h["context"]["street"], "preflop")
        masses = {r.cards: r.effective_weight for r in rows}
        self.assertAlmostEqual(masses[("Ks", "As")], 0.20)
        self.assertAlmostEqual(masses[("Ad", "Ah")], 0.10)

    def test_published_fixtures(self):
        with (FIXTURES / "manual.jsonl").open() as f:
            _, rows = x.read_exchange(f)
        self.assertEqual(len(rows), 2)
        with (FIXTURES / "strategy.jsonl").open() as f:
            _, rows = x.read_exchange(f, verify_evidence=verify)
        self.assertAlmostEqual(rows[0].effective_weight, .1)
        for file in sorted(FIXTURES.glob("invalid-*.jsonl")):
            with self.subTest(file=file.name), file.open() as f:
                self.assertCode(file.stem.split("-", 1)[1], x.read_exchange, f, verify_evidence=verify)


if __name__ == "__main__":
    unittest.main()
