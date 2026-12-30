"""Restricted synthetic flop fixtures for installed multiway certification."""
from multiway_share_oracle import DECK

BOARD = ("2c", "3d", "4h")
RUNOUT_CARDS = ("Ks", "Kd", "5c", "8s", "7d")
POCKETS = (
    (("As", "5s", "9c", "9d", "7c", "6c"), ("Ah", "6h", "Td", "Jh", "8d", "7s")),
    (("Kc", "Kh", "Qc", "Qh", "Jc", "Js"), ("As", "Ts", "9s", "8h", "6d", "5h")),
    (("Ad", "5d", "8c", "8d", "7h", "6s"), ("Ac", "4c", "Tc", "Th", "Qd", "Jd")),
    (("2d", "2h", "3c", "3h", "4d", "4s"),),
)


def extended_fixture(size, players):
    ranges = [[(h[:size], i + 1) for i, h in enumerate(seat)]
              for seat in POCKETS[:players]]
    used = set(BOARD + RUNOUT_CARDS) | {c for seat in ranges for h, _ in seat for c in h}
    return ranges, sorted(DECK - used)
