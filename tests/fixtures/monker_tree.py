#!/usr/bin/env python3
"""Write a native Monker preflop push/fold tree with a chosen header.

The header is what a native `.tree` file states about the table: the seats,
their committed posts, the dead money and their stacks.  Amounts are in the
file's own money scale; the reader anchors the scale on the big blind, so
`--committed 1000,2000` converts to SB 0.5 and BB 1 at `--sb 0.5 --bb 1`.

Only the header and a two-branch push/fold topology are written, which is
enough to seat a game and compare its identity.  There is no ranges block, so
the caller supplies ranges on the command line.

    python3 monker_tree.py --output spot.tree --committed 1000,2000

Used by tests/check_pe_preflop_monker_identity.cmake.
"""

from __future__ import annotations

import argparse
import struct

SIGNATURE = 33487
FORMAT = 1


def _node(players: int, acted: int, live: int, shoved: int) -> bytes:
    """Preorder node: child count, then each action code and its child.

    Action 0 folds.  Facing no shove, action 1 is the all-in (3); facing a
    shove, it is the call (1).  A node with one live seat left, or with every
    seat acted, is a leaf.
    """
    data = struct.pack(">H", 2)
    for action in range(2):
        folds = action == 0
        code = 0 if folds else (1 if shoved else 3)
        remaining = live - 1 if folds else live
        data += struct.pack(">H", code)
        if remaining <= 1 or acted + 1 == players:
            data += struct.pack(">H", 0)
        else:
            data += _node(players, acted + 1, remaining, shoved or not folds)
    return data


def build(players: int, committed: list[int], dead_money: int, stack: int,
          first_to_act: int = 0) -> bytes:
    """The whole file: header, tree, and an empty ranges block."""
    if players < 2 or len(committed) != players:
        raise ValueError("committed needs one amount per seat")
    data = struct.pack(">q", SIGNATURE)
    data += struct.pack(">i", FORMAT)
    data += struct.pack(">i", players)
    data += struct.pack(">i", first_to_act)
    data += struct.pack(">i", 0)  # street: preflop
    data += b"".join(struct.pack(">i", amount) for amount in committed)
    data += struct.pack(">i", dead_money)
    data += struct.pack(">i", stack) * players
    data += _node(players, 0, players, 0)
    data += b"\x00"  # no ranges block
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    parser.add_argument("--players", type=int, default=2)
    parser.add_argument("--committed", required=True,
                        help="comma-separated post per seat, in file units")
    parser.add_argument("--dead-money", type=int, default=0,
                        help="dead money in file units")
    parser.add_argument("--stack", type=int, default=10000,
                        help="stack per seat in file units")
    parser.add_argument("--first-to-act", type=int, default=0)
    args = parser.parse_args()
    committed = [int(value) for value in args.committed.split(",")]
    data = build(args.players, committed, args.dead_money, args.stack,
                 args.first_to_act)
    with open(args.output, "wb") as handle:
        handle.write(data)
    print("%s: %d bytes" % (args.output, len(data)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
