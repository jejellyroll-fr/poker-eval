import copy
import gzip
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import frozen_turn_audit as frozen
from . import independent_turn_br as oracle
from . import independent_plo_rank as ranks
from . import plo_turn_quality as game


class FrozenTurnAuditTests(unittest.TestCase):
    def test_source_digest_normalizes_checkout_line_endings(self):
        with tempfile.TemporaryDirectory() as temp:
            lf, crlf = Path(temp) / "lf.py", Path(temp) / "crlf.py"
            lf.write_bytes(b"first\nsecond\n")
            crlf.write_bytes(b"first\r\nsecond\r\n")
            self.assertEqual(frozen.matched.source_digest(lf), frozen.matched.source_digest(crlf))
            crlf.write_bytes(b"changed\r\n")
            self.assertNotEqual(frozen.matched.source_digest(lf), frozen.matched.source_digest(crlf))

    def test_recorded_policies(self):
        path = Path(__file__).with_name("frozen_turn_policies_v1.json.gz")
        with gzip.open(path, "rt", encoding="utf-8") as source:
            report = json.load(source)
        self.assertEqual(frozen.audit(report), {"runs": 12, "verified_checkpoints": 36})
        self.assertEqual(report["sizes"], [4, 5, 6])
        self.assertEqual(report["checkpoints"], [10, 100, 500])

    def test_independent_response_and_mutations(self):
        rows = [(0, 0, "Kc", "Ad", 1., .25), (1, 0, "Kc", "Ad", 0., .75)]
        for mode in game.MODES:
            policies = {}
            records = game.train(rows, mode, (1, 5), policy_observer=policies.__setitem__)
            for record in records:
                policy = policies[record["iteration"]]
                oracle.verify(rows, policy, mode, record)
                with self.assertRaises(ValueError):
                    oracle.verify(rows, policy, mode, dict(record, original_nashconv_bb=999))
                with self.assertRaises(ValueError):
                    oracle.verify(rows, policy, mode, dict(record, abstract_nashconv_bb=999))
                for player in (0, 1):
                    self.assertAlmostEqual(oracle.evaluate(rows, policy, mode, player, abstract_response=True),
                                           game.evaluate(rows, policy, mode, player, abstract_response=True))
            policy = copy.copy(policies[1])
            policy.pop(next(iter(policy)))
            with self.assertRaises(ValueError):
                oracle.evaluate(rows, policy, mode)
            policy = dict(policies[1], unexpected=.5)
            with self.assertRaises(ValueError):
                oracle.evaluate(rows, policy, mode)

    def test_duplicate_serialized_policy_is_rejected(self):
        records = frozen.encode_policy(game.uniform_policy(game.deals()))
        with self.assertRaises(ValueError):
            frozen.decode_policy(records + records[:1])

    def test_independent_ranks_and_deal_validation(self):
        wheel = ("Ac", "2c", "3c", "4c", "5c")
        six = ("2c", "3c", "4c", "5c", "6c")
        quads = ("Ac", "Ad", "Ah", "As", "Kc")
        self.assertLess(ranks.five_score(wheel), ranks.five_score(six))
        self.assertLess(ranks.five_score(quads), ranks.five_score(wheel))
        with self.assertRaises(ValueError):
            ranks.five_score(("Ac",) * 5)
        spec = frozen.matched.specification(4)
        rows = frozen.verified_deals(spec)
        bad = list(rows)
        bad[0] = (*bad[0][:4], 0. if bad[0][4] != 0 else 1., bad[0][5])
        with patch.object(frozen.matched.multi, "make_deals", return_value=bad):
            with self.assertRaisesRegex(ValueError, "showdown"):
                frozen.verified_deals(spec)
        bad[0] = (*rows[0][:5], rows[0][5] * 2)
        with patch.object(frozen.matched.multi, "make_deals", return_value=bad):
            with self.assertRaisesRegex(ValueError, "weight"):
                frozen.verified_deals(spec)


if __name__ == "__main__":
    unittest.main()
