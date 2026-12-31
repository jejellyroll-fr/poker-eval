import copy
import json
import unittest

from research.cd_cfr.plo_river_campaign import fixture
from research.learned_schedules.plo4_matched import MatchedRiver, run, verify
from research.learned_schedules.plo4_replay_checkpoint import advance, checkpoint, digest, restore
from research.learned_schedules.plo4_transfer import MODEL
from research.learned_schedules.dpcfr import validate_model


class PloScheduleResumeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from research.cd_cfr.plo_river_campaign import SPOTS
        cls.game = fixture(json.loads(SPOTS.read_text())["spots"][0], hands=4)
        cls.model = validate_model(json.loads(MODEL.read_text()))

    def test_resume_matches_uninterrupted_state(self):
        for mode in ("learned", "pcfr_plus", "dcfr", "hs_pcfr15"):
            result = run(self.game, mode, self.model, horizon=20)
            self.assertEqual(verify(self.game, result, self.model), 2)
            for completed in (0, 7, 20):
                saved = json.loads(json.dumps(checkpoint(self.game, result, completed)))
                resumed, replay = restore(self.game, result, saved)
                advance(resumed, replay, 20)
                whole = MatchedRiver(self.game, mode)
                advance(whole, replay, 20)
                for name in ("iteration", "regrets", "predictions", "previous", "averages"):
                    self.assertEqual(getattr(resumed, name), getattr(whole, name))
                self.assertEqual(resumed.gap(), whole.gap())

    def test_reject_changed_state_or_schedule(self):
        result = run(self.game, "pcfr_plus", self.model, horizon=20)
        saved = checkpoint(self.game, result, 7)
        changed = copy.deepcopy(saved)
        changed["body"]["state"]["averages"][0][0] = -1
        with self.assertRaisesRegex(ValueError, "identity"):
            restore(self.game, result, changed)
        changed["sha256"] = digest(changed["body"])
        with self.assertRaisesRegex(ValueError, "probability"):
            restore(self.game, result, changed)
        altered = copy.deepcopy(result)
        altered["schedule"][0] = (0., 0., 3.)
        with self.assertRaisesRegex(ValueError, "schedule identity"):
            restore(self.game, altered, saved)
        with self.assertRaises(ValueError):
            checkpoint(self.game, result, 21)
        resumed, replay = restore(self.game, result, saved)
        with self.assertRaisesRegex(ValueError, "identity"):
            advance(MatchedRiver(self.game, "dcfr"), replay, 20)


if __name__ == "__main__":
    unittest.main()
