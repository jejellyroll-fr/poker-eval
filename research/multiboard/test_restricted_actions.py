import unittest
import json
from pathlib import Path

from restricted_actions import legal_actions
from settlement import ModelError


class RestrictedActionsTests(unittest.TestCase):
    def test_pot_limit_and_raise_rights(self):
        base = dict(to_call=10, pot=30, limit="pl", can_raise=True)
        self.assertEqual(legal_actions(stack=50, **base), ["fold", "all-in"])
        self.assertEqual(legal_actions(stack=51, **base), ["fold"])
        self.assertEqual(legal_actions(stack=9, **{**base, "can_raise": False}), ["fold", "all-in"])
        self.assertEqual(legal_actions(stack=11, **{**base, "can_raise": False}), ["fold"])

    def test_fixed_limit_and_check(self):
        base = dict(to_call=10, pot=30, limit="fl", can_raise=True, fixed_raise=10)
        self.assertEqual(legal_actions(stack=20, **base), ["fold", "all-in"])
        self.assertEqual(legal_actions(stack=21, **base), ["fold"])
        self.assertEqual(legal_actions(stack=5, to_call=0, pot=20, limit="nl", can_raise=True),
                         ["check", "all-in"])
        self.assertEqual(legal_actions(stack=5, to_call=0, pot=20, limit="nl", can_raise=False),
                         ["check"])

    def test_invalid_rules(self):
        for kwargs in (dict(limit="fl"), dict(limit="nl", fixed_raise=10), dict(limit="unknown")):
            with self.assertRaises(ModelError):
                legal_actions(stack=10, to_call=0, pot=10, can_raise=True, **kwargs)

    def test_five_player_decisions(self):
        data = json.loads(Path(__file__).with_name("five-player-restricted-v1.json").read_text())
        self.assertEqual([legal_actions(**seat) for seat in data["decisions"]],
                         [["fold", "all-in"], ["fold"], ["fold", "all-in"],
                          ["fold", "all-in"], ["check"]])


if __name__ == "__main__":
    unittest.main()
