"""Finite Kuhn control that merges J/Q private information for both players.

The underlying deals, actions and payoffs are those of OpenSpiel Kuhn.
Only the information-state representation is changed.
"""
import pyspiel

_TYPE = pyspiel.GameType(
    short_name="research_kuhn_low_card",
    long_name="Research Kuhn with merged low cards",
    dynamics=pyspiel.GameType.Dynamics.SEQUENTIAL,
    chance_mode=pyspiel.GameType.ChanceMode.EXPLICIT_STOCHASTIC,
    information=pyspiel.GameType.Information.IMPERFECT_INFORMATION,
    utility=pyspiel.GameType.Utility.ZERO_SUM,
    reward_model=pyspiel.GameType.RewardModel.TERMINAL,
    max_num_players=2, min_num_players=2,
    provides_information_state_string=True,
    provides_information_state_tensor=False,
    provides_observation_string=False,
    provides_observation_tensor=False,
)


def abstract_information_state(info):
    if not info or info[0] not in "012":
        raise ValueError("unexpected Kuhn information state")
    return ("L" if info[0] in "01" else "H") + info[1:]


class MergedKuhnGame(pyspiel.Game):
    def __init__(self, params=None):
        info = pyspiel.GameInfo(num_distinct_actions=2, max_chance_outcomes=3,
                                num_players=2, min_utility=-2.0, max_utility=2.0,
                                utility_sum=0.0, max_game_length=3)
        super().__init__(_TYPE, info, {})

    def new_initial_state(self):
        return MergedKuhnState(self, pyspiel.load_game("kuhn_poker").new_initial_state())

    def __deepcopy__(self, memo):
        memo[id(self)] = self
        return self


class MergedKuhnState(pyspiel.State):
    def __init__(self, game, underlying):
        super().__init__(game)
        self.game = game
        self.underlying = underlying

    def __deepcopy__(self, memo):
        clone = type(self)(self.game, self.underlying.clone())
        memo[id(self)] = clone
        return clone

    def current_player(self):
        return self.underlying.current_player()

    def _legal_actions(self, player):
        return self.underlying.legal_actions(player)

    def chance_outcomes(self):
        return self.underlying.chance_outcomes()

    def _apply_action(self, action):
        self.underlying.apply_action(action)

    def _action_to_string(self, player, action):
        return self.underlying.action_to_string(player, action)

    def information_state_string(self, player):
        return abstract_information_state(self.underlying.information_state_string(player))

    def is_terminal(self):
        return self.underlying.is_terminal()

    def returns(self):
        return self.underlying.returns()

    def __str__(self):
        return str(self.underlying)


pyspiel.register_game(_TYPE, MergedKuhnGame)
