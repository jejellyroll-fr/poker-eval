"""Tiny PLO betting trees for the independent sequence-form oracle.

This research-only OpenSpiel game models one bounded betting street after a
weighted PLO deal. Its action set is check, bet, fold, and call; it is not a
production poker-game implementation or a full betting abstraction.
"""

import pyspiel

from plo_reference import load_weighted_plo_fixture


CHECK = 0
BET = 1
FOLD = 2
CALL = 3

_GAME_TYPE = pyspiel.GameType(
    short_name="research_weighted_plo_subgame",
    long_name="Research Weighted PLO Subgame",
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


class WeightedPloSubgame(pyspiel.Game):
    """A bounded check/bet/fold/call tree over independent weighted PLO deals."""

    def __init__(self, board_cards, outcomes):
        self.board_cards = tuple(board_cards)
        self.outcomes = tuple(outcomes)
        if not self.outcomes:
            raise ValueError("weighted PLO subgame requires legal terminal deals")
        chance_mass = sum(float(outcome["probability"]) for outcome in self.outcomes)
        if abs(chance_mass - 1.0) > 1e-12:
            raise ValueError("weighted PLO subgame chance probabilities must sum to one")
        info = pyspiel.GameInfo(
            num_distinct_actions=max(4, len(self.outcomes)),
            max_chance_outcomes=len(self.outcomes),
            num_players=2,
            min_utility=-2.0,
            max_utility=2.0,
            utility_sum=0.0,
            max_game_length=4,
        )
        super().__init__(_GAME_TYPE, info, {})

    @classmethod
    def from_fixture(cls, fixture_path, street):
        fixture = load_weighted_plo_fixture(fixture_path)
        scenario = next((item for item in fixture["scenarios"]
                         if item["street"] == street), None)
        if scenario is None:
            raise ValueError("PLO fixture does not contain a {} scenario".format(street))
        return cls(scenario["board_cards"], scenario["outcomes"])

    def new_initial_state(self):
        return WeightedPloSubgameState(self)

    def __deepcopy__(self, memo):
        # Child states share the immutable board and deal distribution.
        memo[id(self)] = self
        return self


pyspiel.register_game(_GAME_TYPE, WeightedPloSubgame)


class WeightedPloSubgameState(pyspiel.State):
    """State with hidden private cards and public one-street betting actions."""

    def __init__(self, game):
        super().__init__(game)
        self.game = game
        self.phase = "chance"
        self.outcome_index = None
        self.history_actions = []
        self.terminal_payoff = None

    def __deepcopy__(self, memo):
        clone = type(self)(self.game)
        memo[id(self)] = clone
        clone.phase = self.phase
        clone.outcome_index = self.outcome_index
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
        return [(index, float(outcome["probability"]))
                for index, outcome in enumerate(self.game.outcomes)]

    def _apply_action(self, action):
        action = int(action)
        if self.phase == "chance":
            if action < 0 or action >= len(self.game.outcomes):
                raise ValueError("invalid weighted PLO chance outcome")
            self.outcome_index = action
            self.phase = "p0_first"
            return

        legal = self._legal_actions(self.current_player())
        if action not in legal:
            raise ValueError("illegal action for weighted PLO betting state")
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

    def _finish_showdown(self, pot_unit):
        outcome = self.game.outcomes[self.outcome_index]
        self._finish(float(outcome["player_0_payoff"]) * pot_unit)

    def _finish(self, player_0_payoff):
        self.terminal_payoff = float(player_0_payoff)
        self.phase = "terminal"

    def is_terminal(self):
        return self.phase == "terminal"

    def returns(self):
        if not self.is_terminal():
            return [0.0, 0.0]
        return [self.terminal_payoff, -self.terminal_payoff]

    def information_state_string(self, player=None):
        if player is None:
            player = self.current_player()
        if player not in (0, 1):
            raise ValueError("information state requested for invalid player")
        if self.outcome_index is None:
            private_cards = ()
            public_board = self.game.board_cards
        else:
            outcome = self.game.outcomes[self.outcome_index]
            private_cards = tuple(sorted(outcome["player_{}_cards".format(player)]))
            river = outcome["river"]
            # A turn fixture samples the river for showdown resolution, but
            # betting information must stop at the public turn board.
            reveal_river = river is not None and len(self.game.board_cards) == 5
            public_board = self.game.board_cards + ((river,) if reveal_river else ())
        board = "".join(public_board)
        hand = "".join(private_cards)
        actions = ",".join(str(action) for action in self.history_actions)
        return "P{}|hand:{}|board:{}|actions:{}".format(player, hand, board, actions)

    def _action_to_string(self, player, action):
        if player == pyspiel.PlayerId.CHANCE:
            return "Deal({})".format(action)
        return {CHECK: "Check", BET: "Bet", FOLD: "Fold", CALL: "Call"}[action]

    def __str__(self):
        if self.outcome_index is None:
            return "WeightedPloSubgame(chance)"
        outcome = self.game.outcomes[self.outcome_index]
        return "WeightedPloSubgame({}, {})".format(
            self.phase, outcome["river"] or "river")
