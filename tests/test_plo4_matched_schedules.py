import copy
import json
import unittest

try:
    from research.learned_schedules.plo4_matched import (
        MatchedRiver, MODEL, MODEL_SHA256, model_hash, run, schedule, verify)
    from research.learned_schedules.plo4_transfer import RiverReference
    from research.cd_cfr.plo_river_campaign import SPOTS, fixture
    AVAILABLE = True
except ImportError:
    AVAILABLE = False


@unittest.skipUnless(AVAILABLE, "optional learned-schedule dependencies unavailable")
class MatchedScheduleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = fixture(json.loads(SPOTS.read_text())["spots"][0], 4)
        cls.model = json.loads(MODEL.read_text())

    def test_fixed_references_match_existing_updates(self):
        for mode, discounted in (("pcfr_plus", False), ("dcfr", True)):
            matched = MatchedRiver(self.game, mode)
            reference = RiverReference(self.game)
            reference.discounted = discounted
            for t in range(1, 21):
                matched.step_schedule(schedule(mode, t, 20, 1, 1, self.model))
                reference.step(2.)
                self.assertEqual(matched.regrets, reference.regrets)
                self.assertEqual(matched.averages, reference.averages)
                self.assertEqual(matched.predictions, reference.predictions)

    def test_distinct_hs_schedules_and_replay(self):
        self.assertEqual(model_hash(self.model), MODEL_SHA256)
        self.assertEqual(schedule("hs_dcfr15", 10, 20, 1, 1, self.model), (2.5, -2., 12.5))
        self.assertEqual(schedule("hs_pcfr30", 20, 20, 1, 1, self.model), (0., 0., 25.))
        for mode in ("learned", "cfr_plus", "hs_dcfr15", "hs_pcfr30"):
            result = run(self.game, mode, self.model, horizon=20)
            self.assertEqual(verify(self.game, result, self.model), 2)
            changed = copy.deepcopy(result)
            changed["schedule"][0] = (1., 1., 1.)
            with self.assertRaises(ValueError):
                verify(self.game, changed, self.model)

    def test_learned_dcfr_observes_each_action_boundary(self):
        class Policy:
            def __init__(self):
                self.observations = []

            def action(self, iteration, horizon, current, initial):
                self.observations.append((iteration, current))
                return (1.5, 0., 2. + abs(current) / 10), 3

        policy = Policy()
        result = run(self.game, "learned_dcfr", self.model, horizon=20, dcfr_model=policy)
        self.assertEqual([x[0] for x in policy.observations], list(range(1, 21, 3)))
        self.assertNotEqual(policy.observations[0][1], policy.observations[1][1])
        replay_policy = Policy()
        self.assertEqual(verify(self.game, result, self.model, replay_policy), 2)
        self.assertEqual(policy.observations, replay_policy.observations)
        with self.assertRaises(ValueError):
            run(self.game, "learned_dcfr", self.model, horizon=20)


if __name__ == "__main__":
    unittest.main()
