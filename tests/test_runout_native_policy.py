from dataclasses import asdict, replace
import json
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
