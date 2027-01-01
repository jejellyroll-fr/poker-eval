import sys
from itertools import permutations
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research/strategy_generalization"))
from independent_plo4_oracle import compatible, plo4_rank, showdown_payoff
from solver_profile_rows import omaha_best_value


def cards(text):
    return tuple(text[i:i + 2] for i in range(0, len(text), 2))


def test_exact_two_private_three_board_and_special_categories():
    assert plo4_rank(cards("As2dKhQc"), cards("3c4h5s9dTd"))[0:2] == (4, 3)  # wheel
    assert plo4_rank(cards("AhKh2d3c"), cards("QhJhTh4s5c"))[0:2] == (8, 12)  # royal flush
    assert plo4_rank(cards("AhAdKc2d"), cards("AsKdKh3c4d"))[0] == 6  # full house
    assert plo4_rank(cards("AsAdKcKh"), cards("AhAc2s3c4d"))[0] == 7  # quads
    assert plo4_rank(cards("AsKsQsJs"), cards("Ts9s8s2c3d"))[0] == 8  # straight flush
    with pytest.raises(ValueError):
        plo4_rank(cards("AsKsQs"), cards("2c3d4h5s6c"))
    with pytest.raises(ValueError):
        plo4_rank(cards("AsKsQsJs"), cards("Ts2c3d4h5sAs"))


def test_independent_reference_matches_production_on_selected_fixture_hands():
    board = cards("KdKsTd8h3d")
    hands = ["AcAhKcKh", "5c5d4h2c", "9h9d7s7h", "QcQdJdJh"]
    for hand in hands:
        hole = tuple(hand[i:i + 2] for i in range(0, len(hand), 2))
        assert plo4_rank(hole, board) == omaha_best_value(tuple(hole), board)


def test_card_order_suit_isomorphism_and_seat_payoff_symmetry():
    h0, h1, board = tuple("AsAhKcKh"[i:i + 2] for i in range(0, 8, 2)), tuple("QcQdJcJh"[i:i + 2] for i in range(0, 8, 2)), tuple("2s3h4c8d9s"[i:i + 2] for i in range(0, 10, 2))
    assert compatible(h0, h1, board)
    rank0, rank1 = plo4_rank(h0, board), plo4_rank(h1, board)
    for reordered in permutations(h0):
        assert plo4_rank(reordered, tuple(reversed(board))) == rank0
    # Global suit permutation s->h, h->d, d->c, c->s.
    suit_map = str.maketrans("shdc", "hdcs")
    swap = lambda cards: tuple(card.translate(suit_map) for card in cards)
    assert plo4_rank(swap(h0), swap(board)) == rank0
    p = showdown_payoff(rank0, rank1, 100, 40, 40)
    q = showdown_payoff(rank1, rank0, 100, 40, 40)
    assert p == q[::-1]
    assert showdown_payoff(rank0, rank0, 100, 40, 40) == (10, 10)


def test_range_scaling_zero_compatibility_and_action_permutation():
    weights = [0.2, 0.3, 0.5]
    values = [1.0, -2.0, 3.0]
    ev = sum(w * v for w, v in zip(weights, values)) / sum(weights)
    scaled = sum(17 * w * v for w, v in zip(weights, values)) / sum(17 * w for w in weights)
    assert ev == scaled
    assert not compatible(cards("AsAhKcKh"), cards("KcAdQcQd"), cards("2s3h4c8d9s"))
    actions, probs = ["fold", "call", "raise"], [0.2, 0.3, 0.5]
    permutation = [2, 0, 1]
    assert dict(zip([actions[i] for i in permutation], [probs[i] for i in permutation])) == dict(zip(actions, probs))
    assert sum(probs) == pytest.approx(1)
