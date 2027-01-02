import copy
import hashlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.discounted_deep_cfr.paper_archive import validate


class PaperArchiveTest(unittest.TestCase):
    def test_hash_and_alpha_are_bound(self):
        raw = "[]\n"
        runs, policies = [], []
        settings = dict(iterations=1, traversals=1, epsilon=0.6, hidden_layers=3,
                        hidden_size=64, train_steps=1, value_steps=1, average_steps=1,
                        batch_size=1, capacity=10, regret_fallback="argmax")
        for baseline in ("learned", "zero"):
            runs.append({"game": "kuhn_poker", "variant": "predictive", "baseline": baseline,
                         "seed": 1, "policy_sha256": hashlib.sha256(raw.encode()).hexdigest()})
            policies.append({"game": "kuhn_poker", "variant": "predictive", "baseline": baseline,
                             "seed": 1, "config": {**settings, "variant": "predictive",
                                                    "baseline": baseline, "seed": 1, "alpha": 2.3,
                                                    "reset_instant": True}, "policy_text": raw})
        archive = {"schema": "neural-cfr-comparison-archive/v1", "policies": policies,
                   "summary": {**settings, "reset_instant": True,
                               "runs": runs, "variants": ["predictive"], "seeds": [1],
                               "alpha_by_variant": {"predictive": 2.3}}}
        self.assertEqual(validate(archive)["policies"], 2)
        changed = copy.deepcopy(archive)
        changed["policies"][0]["config"]["alpha"] = 2
        with self.assertRaisesRegex(ValueError, "alpha"):
            validate(changed)
        changed = copy.deepcopy(archive)
        changed["policies"][0]["policy_text"] = "{}"
        with self.assertRaisesRegex(ValueError, "hash"):
            validate(changed)


if __name__ == "__main__":
    unittest.main()
