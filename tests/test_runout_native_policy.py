from dataclasses import asdict, replace
import csv
import hashlib
import json
import os
from pathlib import Path
import tempfile
import subprocess
import sys
import unittest

from research.runout_strategy_reports.native_policy import load_policy_decision
from research.runout_strategy_reports.report import Identity


class NativePolicyTests(unittest.TestCase):
    def setUp(self):
        self.identity = Identity("tree", "family", "generation", "plo4-high-hu", ((0, "check"),),
                                 1, "river", (0, 1, 2, 3, 4), ("fold", "call"), "bb", "own-reach")
        hashes = {k: "sha256:" + str(i) * 64 for i, k in enumerate(
            ("decision_context_hash", "source_policy_sha256", "source_rows_sha256"), 1)}
        self.header = dict(hashes, schema="pe-strategy-policy-rows/v1", row_count=2,
                           hand_card_count=4, action_count=2, fallback="source_policy")
        self.rows = [dict(hashes, schema="pe-strategy-policy-row/v1", ordinal=i,
                          hand_id=hex(sum(1 << c for c in range(5 + i * 4, 9 + i * 4))),
                          reach_weight=w, source_action_probabilities=[p, 1-p],
                          candidate_action_probabilities=[.5, .5], conditional_action_ev=[0, 2])
                     for i, (w, p) in enumerate(((1, .2), (3, .8)))]

    def load(self, rows=None, **kwargs):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "policy.jsonl"
            path.write_text("\n".join(json.dumps(r) for r in [self.header, *(rows or self.rows)]) + "\n")
            return load_policy_decision(path, kwargs.get("identity", self.identity),
                                        kwargs.get("context", self.header["decision_context_hash"]),
                                        kwargs.get("actions", self.identity.actions),
                                        kwargs.get("total", 8), kwargs.get("policy", "source"))

    def test_joint_deals_must_match_native_private_width(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            (path / "policy.jsonl").write_text("\n".join(json.dumps(r) for r in [self.header, *self.rows]))
            child = asdict(self.identity)
            manifest = {"schema": "pe-reach-input/v1", "mode": "next_card", "board": [0, 1, 2, 3],
                        "dead": [], "template": dict(child, board=[0, 1, 2, 3]),
                        "rows": [{"id": 4, "identity": child, "native_policy": {
                            "path": "policy.jsonl", "context_hash": self.header["decision_context_hash"],
                            "action_ids": list(self.identity.actions), "total_weight": 8}}],
                        "joint_deals": [{"pockets": [[5, 6], [7, 8]], "weight": 1,
                            "reach": [[c, 1] for c in range(4, 52) if c not in (5, 6, 7, 8)]}]}
            (path / "input.json").write_text(json.dumps(manifest))
            result = subprocess.run([sys.executable, "-m", "research.runout_strategy_reports",
                                     str(path / "input.json")], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertIn("different private-card widths", result.stderr)
            manifest["joint_deals"] = [{"pockets": [[13, 14, 15, 16], [17, 18, 19, 20]], "weight": 1,
                "reach": [[c, .5] for c in range(4, 52) if c not in range(13, 21)]}]
            (path / "input.json").write_text(json.dumps(manifest))
            command = [sys.executable, "-m", "research.runout_strategy_reports", str(path / "input.json")]
            result = subprocess.run(command, capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(result.stdout)["hand_card_count"], 4)
            self.assertAlmostEqual(json.loads(result.stdout)["rows"][0]["reach"], .5)
            manifest["joint_deals"][0]["reach"] = [[c, .25] for c in range(4, 52) if c not in range(13, 21)]
            (path / "input.json").write_text(json.dumps(manifest))
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("conditional reach differ", result.stderr)

    def test_weighted_projection(self):
        decision, binding = self.load()
        self.assertAlmostEqual(decision.frequencies[0], .65)
        self.assertEqual(decision.reach, .5)
        self.assertEqual(decision.ev, (0, 2))
        self.assertEqual(len(binding["export_sha256"]), 64)
        candidate, _ = self.load(policy="candidate")
        self.assertEqual(candidate.frequencies, (.5, .5))

    def test_refuses_unbound_or_invalid_evidence(self):
        for kwargs in ({"context": "wrong"}, {"actions": ("call", "fold")}, {"total": 2},
                       {"identity": replace(self.identity, board=(0, 1, 2, 3, 5))}):
            with self.assertRaises(ValueError):
                self.load(**kwargs)
        broken = [dict(self.rows[0], source_policy_sha256="wrong"), self.rows[1]]
        with self.assertRaises(ValueError):
            self.load(broken)

    def test_missing_ev_and_zero_reach(self):
        rows = [dict(self.rows[0], conditional_action_ev=None), self.rows[1]]
        self.assertIsNone(self.load(rows)[0].ev)
        rows = [dict(r, reach_weight=0) for r in self.rows]
        decision, _ = self.load(rows)
        self.assertIsNone(decision.frequencies)
        self.assertEqual(decision.reach, 0)
        self.assertIsNone(decision.frequencies)

    def test_dead_cards_reject_blocked_native_hands(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "policy.jsonl"
            path.write_text("\n".join(json.dumps(r) for r in [self.header, *self.rows]))
            args = (path, self.identity, self.header["decision_context_hash"], self.identity.actions, 8)
            _, binding = load_policy_decision(*args, dead_cards=(20,))
            self.assertEqual(binding["dead_cards"], [20])
            for dead in ((5,), (20, 20), (52,), (True,)):
                with self.assertRaises(ValueError):
                    load_policy_decision(*args, dead_cards=dead)
            manifest = {"schema": "pe-reach-input/v1", "mode": "next_card", "board": [0, 1, 2, 3],
                        "dead": [5], "template": dict(asdict(self.identity), board=[0, 1, 2, 3]),
                        "rows": [{"id": 4, "identity": dict(asdict(self.identity), board=[0, 1, 2, 3, 4]),
                                  "native_policy": {"path": path.name,
                                      "context_hash": self.header["decision_context_hash"],
                                      "action_ids": list(self.identity.actions), "total_weight": 8}}]}
            manifest_path = Path(temp) / "input.json"
            manifest_path.write_text(json.dumps(manifest))
            result = subprocess.run([sys.executable, "-m", "research.runout_strategy_reports", str(manifest_path)],
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("blocked private hand", result.stderr)
            self.assertEqual(result.stdout, "")

    def test_export_digest_pin_rejects_replaced_file(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "policy.jsonl"
            data = "\n".join(json.dumps(r) for r in [self.header, *self.rows]).encode()
            path.write_bytes(data)
            digest = hashlib.sha256(data).hexdigest()
            args = (path, self.identity, self.header["decision_context_hash"], self.identity.actions, 8)
            _, binding = load_policy_decision(*args, export_sha256=digest)
            self.assertTrue(binding["export_pinned"])
            path.write_bytes(data + b"\n")
            with self.assertRaisesRegex(ValueError, "digest"):
                load_policy_decision(*args, export_sha256=digest)

    def test_explicit_holdem_binding_and_card_counts(self):
        self.identity = replace(self.identity, game="nlhe-high-hu")
        self.header["hand_card_count"] = 2
        for i, row in enumerate(self.rows):
            row["hand_id"] = hex((1 << (10 + 2*i)) | (1 << (11 + 2*i)))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "holdem.jsonl"
            path.write_text("\n".join(json.dumps(r) for r in [self.header, *self.rows]))
            args = (path, self.identity, self.header["decision_context_hash"], self.identity.actions, 8)
            with self.assertRaises(ValueError):
                load_policy_decision(*args)
            decision, binding = load_policy_decision(*args, hand_card_count=2)
            self.assertAlmostEqual(decision.frequencies[0], .65)
            self.assertEqual(binding["hand_card_count"], 2)
            child = asdict(self.identity)
            manifest = {"schema": "pe-reach-input/v1", "mode": "next_card", "board": [0, 1, 2, 3],
                        "dead": [], "template": dict(child, board=[0, 1, 2, 3]),
                        "rows": [{"id": 4, "identity": child, "native_policy": {
                            "path": path.name, "context_hash": self.header["decision_context_hash"],
                            "action_ids": list(self.identity.actions), "total_weight": 8,
                            "hand_card_count": 2}}]}
            manifest_path = Path(temp) / "input.json"
            manifest_path.write_text(json.dumps(manifest))
            output = subprocess.check_output([sys.executable, "-m", "research.runout_strategy_reports",
                                              str(manifest_path)])
            self.assertEqual(json.loads(output)["native_policy_bindings"][0]["hand_card_count"], 2)
            self.rows[0]["hand_id"] = hex((1 << 0) | (1 << 10))
            path.write_text("\n".join(json.dumps(r) for r in [self.header, *self.rows]))
            with self.assertRaises(ValueError):
                load_policy_decision(*args, hand_card_count=2)

    def test_holdem_public_and_private_blockers(self):
        from research.runout_strategy_reports.report import ordered_runouts
        flop = (0, 14, 28)
        self.assertEqual(len(list(ordered_runouts(flop))), 49)
        self.assertEqual(len(list(ordered_runouts(flop, (4, 5)))), 47)
        self.assertEqual(len(list(ordered_runouts(flop, (4, 5, 6, 7)))), 45)
        ordered = set(ordered_runouts(flop, (4, 5, 6, 7), 2))
        self.assertEqual(len(ordered), 45 * 44)
        self.assertIn((8, 9), ordered)
        self.assertIn((9, 8), ordered)
        self.assertNotIn((4, 9), ordered)

    @unittest.skipUnless(os.environ.get("PE_STRATEGY_RULES"), "native strategy rules executable not supplied")
    def test_native_omaha_widths(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            with (root / "tests/fixtures/strategy_rules_context.csv").open(newline="") as source:
                context = list(csv.reader(source))
            context[2][4:9] = ["3", "1", "2", "5", "31"]
            context_path = temp / "context.csv"
            with context_path.open("w", newline="") as output:
                csv.writer(output).writerows(context)
            with (root / "tests/fixtures/strategy_rules_rows_ev.csv").open(newline="") as source:
                original = list(csv.reader(source))
            for count in (4, 5, 6):
                rows = [r[:] for r in original]
                for i, row in enumerate(rows[2:]):
                    row[0] = hex(((1 << count) - 1) << (5 + count * i))
                rows_path, policy_path = temp / f"rows-{count}.csv", temp / f"policy-{count}.jsonl"
                with rows_path.open("w", newline="") as output:
                    csv.writer(output).writerows(rows)
                subprocess.run([os.environ["PE_STRATEGY_RULES"], "--context-csv", str(context_path),
                                "--rows-csv", str(rows_path), "--hand-card-count", str(count),
                                "--feature-dimensions", "0x700", "--max-criteria", "2",
                                "--max-candidates", "1000", "--max-rules", "16", "--mode", "dominant",
                                "--conditional-ev-provenance", "sha256:" + "0" * 63 + "1",
                                "--policy-rows-jsonl", str(policy_path)], check=True, capture_output=True)
                header = json.loads(policy_path.read_text().splitlines()[0])
                decision, _ = load_policy_decision(policy_path, self.identity,
                    header["decision_context_hash"], self.identity.actions, 3, hand_card_count=count)
                self.assertAlmostEqual(decision.reach, 1)

    def test_cli_native_binding(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "policy.jsonl").write_text("\n".join(json.dumps(r) for r in [self.header, *self.rows]))
            identity = asdict(self.identity)
            manifest = {"schema": "pe-reach-input/v1", "mode": "flop_jobs", "template":
                        dict(identity, board=[0, 1, 2], street="flop"),
                        "targets": {"a": {"board": [0, 1, 2], "weight": 1}},
                        "rows": []}
            # A native row describes a river decision, so use next-card mode.
            manifest.update(mode="next_card", board=[0, 1, 2, 3], dead=[],
                            template=dict(identity, board=[0, 1, 2, 3]),
                            rows=[{"id": 4, "identity": identity, "native_policy": {
                                "path": "policy.jsonl", "context_hash": self.header["decision_context_hash"],
                                "action_ids": list(self.identity.actions), "total_weight": 8}}])
            path = root / "input.json"
            path.write_text(json.dumps(manifest))
            output = subprocess.check_output([sys.executable, "-m", "research.runout_strategy_reports", str(path)])
            report = json.loads(output)
            self.assertAlmostEqual(report["frequencies"][0], .65)
            self.assertEqual(report["native_policy_bindings"][0]["context_hash"], self.header["decision_context_hash"])

    def test_parallel_native_load_matches_serial_and_rejects_bad_workers(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            rows = [dict(row, hand_id=hex(sum(1 << c for c in range(20 + 4*i, 24 + 4*i))))
                    for i, row in enumerate(self.rows)]
            (root / "policy.jsonl").write_text("\n".join(json.dumps(r) for r in [self.header, *rows]))
            identity = asdict(self.identity)
            binding = {"path": "policy.jsonl", "context_hash": self.header["decision_context_hash"],
                       "action_ids": list(self.identity.actions), "total_weight": 8}
            manifest = {"schema": "pe-reach-input/v1", "mode": "next_card", "board": [0, 1, 2, 3],
                        "dead": [], "template": dict(identity, board=[0, 1, 2, 3]),
                        "rows": [{"id": card, "identity": dict(identity, board=[0, 1, 2, 3, card]),
                                  "native_policy": binding} for card in (4, 5)]}
            path = root / "input.json"
            path.write_text(json.dumps(manifest))
            command = [sys.executable, "-m", "research.runout_strategy_reports", str(path)]
            serial = subprocess.check_output(command + ["--workers", "1"])
            self.assertEqual(serial, subprocess.check_output(command + ["--workers", "3"]))
            manifest["rows"].reverse()
            path.write_text(json.dumps(manifest))
            self.assertEqual(serial, subprocess.check_output(command + ["--workers", "3"]))
            failed = subprocess.run(command + ["--workers", "0"], capture_output=True)
            self.assertNotEqual(failed.returncode, 0)
            self.assertEqual(failed.stdout, b"")


if __name__ == "__main__":
    unittest.main()
