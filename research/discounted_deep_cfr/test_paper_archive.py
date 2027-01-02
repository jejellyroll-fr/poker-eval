import copy
import hashlib
import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.discounted_deep_cfr.paper_archive import GAMES, pack, read_inside, validate
from research.discounted_deep_cfr.paper_matched_summary import summarize


class PaperArchiveTest(unittest.TestCase):
    def test_hash_and_alpha_are_bound(self):
        raw = "[]\n"
        runs, policies = [], []
        settings = dict(iterations=1, traversals=1, epsilon=0.6, hidden_layers=3,
                        hidden_size=64, train_steps=1, value_steps=1, average_steps=1,
                        batch_size=1, capacity=10, regret_fallback="argmax")
        for game in GAMES:
            for baseline in ("learned", "zero"):
                runs.append({"game": game, "variant": "predictive", "baseline": baseline,
                             "seed": 1, "policy_sha256": hashlib.sha256(raw.encode()).hexdigest(),
                             "exploitability": 1., "utility_scale": 2., "normalized_exploitability": .5})
                policies.append({"game": game, "variant": "predictive", "baseline": baseline,
                                 "seed": 1, "config": {**settings, "game": game, "fixture": None,
                                                        "variant": "predictive", "baseline": baseline,
                                                        "seed": 1, "alpha": 2.3, "reset_instant": True},
                                 "policy_text": raw})
        archive = {"schema": "neural-cfr-comparison-archive/v1", "policies": policies,
                   "summary": {**settings, "reset_instant": True,
                               "runs": runs, "variants": ["predictive"], "seeds": [1],
                               "alpha_by_variant": {"predictive": 2.3}}}
        self.assertEqual(validate(archive)["policies"], 6)
        changed = copy.deepcopy(archive)
        changed["policies"][0]["config"]["alpha"] = 2
        with self.assertRaisesRegex(ValueError, "alpha"):
            validate(changed)
        changed = copy.deepcopy(archive)
        changed["policies"][0]["policy_text"] = "{}"
        with self.assertRaisesRegex(ValueError, "hash"):
            validate(changed)
        for change in ("missing_game", "game", "normalized"):
            changed = copy.deepcopy(archive)
            if change == "missing_game":
                changed["summary"]["runs"] = [r for r in runs if r["game"] != GAMES[-1]]
            elif change == "game":
                changed["policies"][0]["config"]["game"] = "wrong"
            else:
                changed["summary"]["runs"][0]["normalized_exploitability"] = .1
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate(changed)

    def test_pack_rejects_traversal_and_links(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaises(ValueError):
                read_inside(root, "..", "secret")
            (root / "summary.json").write_text(json.dumps({"variants": ["../../escape"], "seeds": [1], "runs": []}))
            with self.assertRaises(ValueError):
                pack(root)
            try:
                (root / "linked").symlink_to(root / "summary.json")
            except OSError:
                return
            with self.assertRaises((ValueError, OSError)):
                read_inside(root, "linked")

    def test_matched_summary_binds_environment_and_parameters(self):
        results = Path(__file__).with_name("results")
        with gzip.open(results / "paper-alpha-bounded-v1.json.gz", "rt") as stream:
            discounted = json.load(stream)
        with gzip.open(results / "paper-alpha-matched-predictive-v2.json.gz", "rt") as stream:
            predictive = json.load(stream)
        expected = json.loads((results / "paper-alpha-matched-summary-v2.json").read_text())
        expected.pop("archive_sha256")
        self.assertEqual(summarize(discounted, predictive), expected)
        measured = copy.deepcopy(predictive)
        for row in measured["summary"]["runs"]:
            row["policy_forward_seconds"] = 0.25
            row["resource_sizes"] = {"model_parameter_bytes": 64,
                                     "strategy_replay_estimated_bytes": 128,
                                     "value_replay_estimated_bytes": 256}
        groups = summarize(discounted, measured)["groups"]
        predictive_group = next(g for g in groups if g["variant"] == "predictive")
        self.assertEqual(predictive_group["metrics"]["model_parameter_bytes"]["median"], 64)
        self.assertEqual(predictive_group["metrics"]["policy_forward_seconds"]["median"], 0.25)
        predictive["summary"]["environment"]["torch"] = "different"
        with self.assertRaisesRegex(ValueError, "environment"):
            summarize(discounted, predictive)
        predictive["summary"]["environment"] = discounted["summary"]["environment"]
        predictive["policies"][0]["config"]["gamma"] = 3
        with self.assertRaisesRegex(ValueError, "paired policy"):
            summarize(discounted, predictive)


if __name__ == "__main__":
    unittest.main()
