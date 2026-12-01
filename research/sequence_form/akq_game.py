"""One-street AKQ poker game for the independent sequence-form oracle."""

from itertools import permutations

import pyspiel


CHECK = 0
BET = 1
FOLD = 2
CALL = 3

_DEALS = tuple(permutations(("A", "K", "Q"), 2))
_RANK = {"Q": 0, "K": 1, "A": 2}

_GAME_TYPE = pyspiel.GameType(
    short_name="research_akq_check_bet",
    long_name="Research AKQ Check-or-Bet Game",
    dynamics=pyspiel.GameType.Dynamics.SEQUENTIAL,
    chance_mode=pyspiel.GameType.ChanceMode.EXPLICIT_STOCHASTIC,
    information=pyspiel.GameType.Information.IMPERFECT_INFORMATION,
    utility=pyspiel.GameType.Utility.ZERO_SUM,
    reward_model=pyspiel.GameType.RewardModel.TERMINAL,
    max_num_players=2,
    min_num_players=2,
    provides_information_state_string=True,
    provides_information_state_tensor=False,
    provides_observation_string=False,
    provides_observation_tensor=False,
)


class AkqPokerGame(pyspiel.Game):
    """AKQ with one ante, one check-or-bet street, and a one-unit bet."""

    def __init__(self):
        info = pyspiel.GameInfo(
            num_distinct_actions=4,
            max_chance_outcomes=len(_DEALS),
            num_players=2,
            min_utility=-2.0,
            max_utility=2.0,
            utility_sum=0.0,
            max_game_length=4,
        )
        super().__init__(_GAME_TYPE, info, {})

    def new_initial_state(self):
        return AkqPokerState(self)

    def __deepcopy__(self, memo):
        # Child states share this immutable game definition.
        memo[id(self)] = self
        return self


pyspiel.register_game(_GAME_TYPE, AkqPokerGame)


class AkqPokerState(pyspiel.State):
    def __init__(self, game):
        super().__init__(game)
        self.game = game
        self.phase = "chance"
        self.deal = None
        self.history_actions = []
        self.terminal_payoff = None

    def __deepcopy__(self, memo):
        clone = type(self)(self.game)
        memo[id(self)] = clone
        clone.phase = self.phase
        clone.deal = self.deal
        clone.history_actions = list(self.history_actions)
        clone.terminal_payoff = self.terminal_payoff
        return clone

    def current_player(self):
        if self.phase == "terminal":
            return pyspiel.PlayerId.TERMINAL
        if self.phase == "chance":
            return pyspiel.PlayerId.CHANCE
        if self.phase in ("p0_first", "p0_response"):
            return 0
        return 1

    def _legal_actions(self, player):
        if self.phase in ("p0_first", "p1_after_check"):
            return [CHECK, BET]
        if self.phase in ("p1_response", "p0_response"):
            return [FOLD, CALL]
        return []

    def chance_outcomes(self):
        if self.phase != "chance":
            raise ValueError("chance outcomes requested outside a chance node")
        probability = 1.0 / len(_DEALS)
        return [(index, probability) for index in range(len(_DEALS))]

    def _apply_action(self, action):
        action = int(action)
        if self.phase == "chance":
            if action < 0 or action >= len(_DEALS):
                raise ValueError("invalid AKQ deal")
            self.deal = _DEALS[action]
            self.phase = "p0_first"
            return

        if action not in self._legal_actions(self.current_player()):
            raise ValueError("illegal action for AKQ betting state")
        self.history_actions.append(action)
        if self.phase == "p0_first":
            self.phase = "p1_after_check" if action == CHECK else "p1_response"
        elif self.phase == "p1_after_check":
            if action == CHECK:
                self._finish_showdown(1.0)
            else:
                self.phase = "p0_response"
        elif self.phase == "p1_response":
            if action == FOLD:
                self._finish(1.0)
            else:
                self._finish_showdown(2.0)
        elif self.phase == "p0_response":
            if action == FOLD:
                self._finish(-1.0)
            else:
                self._finish_showdown(2.0)
        else:
            raise ValueError("cannot apply a betting action to a terminal state")

    def _finish_showdown(self, pot_multiplier):
        player_0_card, player_1_card = self.deal
        winner_sign = 1.0 if _RANK[player_0_card] > _RANK[player_1_card] else -1.0
        self._finish(winner_sign * pot_multiplier)

    def _finish(self, player_0_payoff):
        self.terminal_payoff = float(player_0_payoff)
        self.phase = "terminal"

    def is_terminal(self):
        return self.phase == "terminal"

    def returns(self):
        if not self.is_terminal():
            return [0.0, 0.0]
        return [self.terminal_payoff, -self.terminal_payoff]

    def information_state_string(self, player):
        if player not in (0, 1):
            raise ValueError("information state requested for invalid player")
        private_card = "?" if self.deal is None else self.deal[player]
        actions = ",".join(str(action) for action in self.history_actions)
        return "P{}|card:{}|actions:{}".format(player, private_card, actions)

    def _action_to_string(self, player, action):
        if player == pyspiel.PlayerId.CHANCE:
            return "Deal({})".format(action)
        return {CHECK: "Check", BET: "Bet", FOLD: "Fold", CALL: "Call"}[action]

    def __str__(self):
        return "AKQ({})".format(self.phase)
