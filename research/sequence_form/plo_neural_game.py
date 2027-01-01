"""Information-state tensor adapter for the bounded weighted PLO research game."""

import sys
from pathlib import Path

import numpy as np
import pyspiel

sys.path.insert(0, str(Path(__file__).resolve().parent))
from plo_game import WeightedPloSubgame

_TYPE = pyspiel.GameType(
    short_name="research_weighted_plo_neural", long_name="Research Weighted PLO Neural",
    dynamics=pyspiel.GameType.Dynamics.SEQUENTIAL,
    chance_mode=pyspiel.GameType.ChanceMode.EXPLICIT_STOCHASTIC,
    information=pyspiel.GameType.Information.IMPERFECT_INFORMATION,
    utility=pyspiel.GameType.Utility.ZERO_SUM, reward_model=pyspiel.GameType.RewardModel.TERMINAL,
    max_num_players=2, min_num_players=2, provides_information_state_string=True,
    provides_information_state_tensor=True, provides_observation_string=False, provides_observation_tensor=False,
)
_RANKS, _SUITS = "23456789TJQKA", "cdhs"
_SIZE = 2 + 52 + 5 * 52 + 3 * 4


def card_index(card):
    if len(card) != 2 or card[0].upper() not in _RANKS or card[1].lower() not in _SUITS:
        raise ValueError(f"invalid card {card}")
    return 4 * _RANKS.index(card[0].upper()) + _SUITS.index(card[1].lower())


class PloNeuralGame:
    """Python adapter over the exact game, with four decision action outputs."""

    def __init__(self, game):
        if not isinstance(game, WeightedPloSubgame):
            raise TypeError("expected a bounded weighted PLO subgame")
        self.game = game

    def __getattr__(self, name):
        return getattr(self.game, name)

    def get_type(self):
        return _TYPE

    def information_state_tensor_size(self):
        return _SIZE

    def num_distinct_actions(self):
        return 4

    def new_initial_state(self):
        return PloNeuralState(self.game.new_initial_state())


class PloNeuralState:
    def __init__(self, state):
        self.state = state

    def __getattr__(self, name):
        return getattr(self.state, name)

    def child(self, action):
        return PloNeuralState(self.state.child(action))

    def clone(self):
        return PloNeuralState(self.state.clone())

    def information_state_tensor(self, player=None):
        if player is None:
            player = self.current_player()
        if player not in (0, 1):
            raise ValueError("information tensor requires a player")
        state = self.state
        tensor = np.zeros(_SIZE, dtype=np.float32)
        tensor[player] = 1
        board = list(state.game.board_cards)
        if state.outcome_index is not None:
            outcome = state.game.outcomes[state.outcome_index]
            for card in outcome[f"player_{player}_cards"]:
                tensor[2 + card_index(card)] = 1
            if outcome["river"] is not None and len(board) == 5:
                board.append(outcome["river"])
        if len(board) > 5 or len(state.history_actions) > 3:
            raise ValueError("state exceeds the bounded PLO tensor layout")
        for position, card in enumerate(board):
            tensor[2 + 52 + 52 * position + card_index(card)] = 1
        for position, action in enumerate(state.history_actions):
            if action not in range(4):
                raise ValueError("invalid betting action")
            tensor[2 + 52 + 5 * 52 + 4 * position + action] = 1
        return tensor.tolist()
