# cython: language_level=3
"""Optional exact, complete-board equity adapter for FPDB integrations."""

cdef extern from "poker_eval/core/enumdefs.h":
    cdef enum:
        game_holdem
        game_holdem8
        game_omaha
        game_omaha5
        game_omaha6
        game_omaha8
        game_omaha85
        game_omaha86

cdef extern from "fpdb3_exact.h":
    int fpdb3_exact(int game, const int *pockets, int width, int players,
                    const int *board, const int *dead, int ndead, double *ev)


def exact_equity(game, pockets, board, dead=()):
    """Return pot shares for explicit pockets on a complete five-card board."""
    games = {"holdem": (game_holdem, 2), "holdem8": (game_holdem8, 2),
             "omaha": (game_omaha, 4), "omaha5": (game_omaha5, 5),
             "omaha6": (game_omaha6, 6), "omaha8": (game_omaha8, 4),
             "omaha5_8": (game_omaha85, 5), "omaha6_8": (game_omaha86, 6)}
    if game not in games:
        raise ValueError("unsupported game")
    cdef int native_game = games[game][0]
    cdef int width = games[game][1]
    cdef int players = len(pockets)
    cdef int hands[72]
    cdef int board_cards[5]
    cdef int dead_cards[52]
    cdef double values[12]
    cdef int i, j, card, ndead
    if not 2 <= players <= 12 or len(board) != 5:
        raise ValueError("expected 2..12 players and a complete board")
    ndead = len(dead)
    if ndead > 52:
        raise ValueError("too many dead cards")
    seen = set()
    def index(text):
        if not isinstance(text, str) or len(text) != 2 or text[0] not in "23456789TJQKA" or text[1] not in "cdhs":
            raise ValueError("invalid card")
        value = "23456789TJQKA".index(text[0]) * 4 + "cdhs".index(text[1])
        if value in seen:
            raise ValueError("duplicate card")
        seen.add(value)
        return value
    for i in range(players):
        if len(pockets[i]) != width:
            raise ValueError("incorrect pocket width")
        for j in range(width):
            hands[i * width + j] = index(pockets[i][j])
    for i in range(5):
        board_cards[i] = index(board[i])
    for i in range(ndead):
        dead_cards[i] = index(dead[i])
    if fpdb3_exact(native_game, hands, width, players, board_cards,
                   dead_cards, ndead, values) != 0:
        raise RuntimeError("native equity enumeration failed")
    return [values[i] for i in range(players)]
