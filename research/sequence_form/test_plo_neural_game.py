import unittest
from pathlib import Path

import numpy as np

from research.sequence_form.plo_neural_game import PloNeuralGame
from plo_game import WeightedPloSubgame


class PloNeuralGameTest(unittest.TestCase):
    def test_tensors_match_information_sets_without_hidden_cards(self):
        fixture = Path(__file__).parent / "fixtures" / "weighted_plo4_showdown_v1.json"
        for street in ("turn", "river"):
            game = PloNeuralGame(WeightedPloSubgame.from_fixture(fixture, street))
            by_info, by_tensor = {}, {}
            stack = [game.new_initial_state()]
            while stack:
                state = stack.pop()
                if state.is_terminal():
                    continue
                if state.is_chance_node():
                    stack.extend(state.child(a) for a, p in state.chance_outcomes() if p > 0)
                    continue
                player = state.current_player()
                info = player, state.information_state_string(player)
                tensor = np.asarray(state.information_state_tensor(player), dtype=np.float32)
                self.assertEqual(tensor.size, game.information_state_tensor_size())
                encoded = tensor.tobytes()
                if info in by_info:
                    self.assertEqual(by_info[info], encoded, "hidden cards leaked into tensor")
                if encoded in by_tensor:
                    self.assertEqual(by_tensor[encoded], info, "distinct information sets collided")
                by_info[info], by_tensor[encoded] = encoded, info
                stack.extend(state.child(a) for a in state.legal_actions(player))
            self.assertTrue(by_info)

    def test_invalid_player_is_rejected(self):
        fixture = Path(__file__).parent / "fixtures" / "weighted_plo4_showdown_v1.json"
        state = PloNeuralGame(WeightedPloSubgame.from_fixture(fixture, "river")).new_initial_state()
        with self.assertRaises(ValueError):
            state.information_state_tensor(2)


if __name__ == "__main__":
    unittest.main()
