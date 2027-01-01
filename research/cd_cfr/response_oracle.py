"""Independent rational best responses for the check/bet river fixture."""
from fractions import Fraction


# History, acting player, policy block, and available actions.
NODES = {"": (0, 0, ("c", "b")), "c": (1, 1, ("c", "b")),
         "cb": (0, 2, ("f", "c")), "b": (1, 3, ("f", "c"))}
BACKWARD = ("cb", "b", "c", "")


def best_response_gap(game, policy):
    """Evaluate each player's best response by information-set backward induction.

    Decisions are shared by all deals with the same private hand and history.
    Counterfactual reach excludes the responding player's own actions.
    """
    n = game["hands"]
    probabilities = list(map(Fraction, policy))
    if len(probabilities) != 4 * n or any(not 0 <= p <= 1 for p in probabilities):
        raise ValueError("invalid policy")
    half, bet = game["half"], game["bet"]
    deals = [(i, j, Fraction(weight, game["mass"]), sign)
             for i, j, weight, sign in game["pairs"]]

    def probability(history, action, hands, choices):
        player, block, actions = NODES[history]
        hand = hands[player]
        if (history, hand) in choices:
            return Fraction(choices[history, hand] == action)
        p = probabilities[block * n + hand]
        return p if action == actions[1] else 1 - p

    def value(history, hands, sign, choices):
        if history not in NODES:
            return {"cc": sign * half, "bf": half, "bc": sign * (half + bet),
                    "cbf": -half, "cbc": sign * (half + bet)}[history]
        return sum((probability(history, action, hands, choices) *
                    value(history + action, hands, sign, choices)
                    for action in NODES[history][2]), Fraction(0))

    def respond(player):
        choices = {}
        for history in BACKWARD:
            actor, _, actions = NODES[history]
            if actor != player:
                continue
            scores = [[Fraction(0), Fraction(0)] for _ in range(n)]
            for i, j, weight, sign in deals:
                hands = (i, j)
                reach = weight
                for depth, action in enumerate(history):
                    prefix = history[:depth]
                    if NODES[prefix][0] != player:
                        reach *= probability(prefix, action, hands, {})
                for index, action in enumerate(actions):
                    scores[hands[player]][index] += reach * value(
                        history + action, hands, sign, choices)
            for hand, row in enumerate(scores):
                index = max(range(2), key=lambda k: row[k] if player == 0 else -row[k])
                choices[history, hand] = actions[index]
        return sum((weight * value("", (i, j), sign, choices)
                    for i, j, weight, sign in deals), Fraction(0))

    # Player 1 minimizes player 0's payoff. The profile value cancels in NashConv.
    return respond(0) - respond(1)
