import copy
import gzip
import json
from pathlib import Path
import unittest

from . import frozen_turn_audit as frozen
from . import independent_turn_br as oracle
from . import plo_turn_quality as game


class FrozenTurnAuditTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
