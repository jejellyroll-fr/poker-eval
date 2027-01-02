"""Independently audit a bounded fixed-bet PLO4 policy exported by the CLI.

Ranks use the Python five-card reference and BR uses rational information-set
backward induction. No production showdown or native BR code is called.
"""
import argparse
from fractions import Fraction
import json
import math
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from research.cd_cfr.response_oracle import best_response_gap
from research.sequence_form.plo_reference import omaha_high_rank


def audit(report):
    frozen = report["frozen_policy"]
    if frozen.get("schema") != "pe-fixed-bet-policy/v1":
        raise ValueError("unsupported frozen policy")
    if not isinstance(frozen["hands"], list) or not 1 <= len(frozen["hands"]) <= 128:
        raise ValueError("invalid range size")
    board_text = report["board"]
    board = tuple(board_text[i:i + 2] for i in range(0, len(board_text), 2))
    ranks, suits = "23456789TJQKA", "cdhs"
    if len(board) != 5 or len(set(board)) != 5 or any(
            len(c) != 2 or c[0] not in ranks or c[1] not in suits for c in board):
        raise ValueError("invalid board")
    hands, weights, strengths = [], [], []
    for row in frozen["hands"]:
        mask, weight = row["mask"], row["weight"]
        if type(mask) is not int or mask <= 0 or mask >> 52 or mask.bit_count() != 4:
            raise ValueError("invalid hand mask")
        cards = tuple(ranks[i % 13] + suits[i // 13] for i in range(52) if mask & (1 << i))
        if set(cards).intersection(board) or not math.isfinite(weight) or weight < 0:
            raise ValueError("invalid hand or weight")
        hands.append(mask)
        weights.append(Fraction(weight))
        strengths.append(omaha_high_rank(cards, board))
    n = len(hands)
    if not 1 <= n <= 128 or n != report["combos_per_range"] or len(set(hands)) != n:
        raise ValueError("invalid range size or duplicate hands")
    blocks = frozen["action1_by_infoset"]
    if len(blocks) != 4 or any(len(block) != n for block in blocks):
        raise ValueError("invalid policy shape")
    if any(not math.isfinite(p) or not 0 <= p <= 1 for block in blocks for p in block):
        raise ValueError("invalid policy probability")
    pot, bet, blind = (frozen[k] for k in ("pot", "bet", "big_blind"))
    if not all(math.isfinite(x) and x > 0 for x in (pot, bet, blind)):
        raise ValueError("invalid betting parameters")
    pairs = [(i, j, weights[i] * weights[j],
              (strengths[i] > strengths[j]) - (strengths[i] < strengths[j]))
             for i in range(n) for j in range(n)
             if not hands[i] & hands[j] and weights[i] and weights[j]]
    mass = sum((p[2] for p in pairs), Fraction(0))
    if not mass:
        raise ValueError("no legal joint range mass")
    game = {"hands": n, "pairs": pairs, "mass": mass,
            "half": Fraction(pot) / 2, "bet": Fraction(bet)}
    # Native keys are open P0, facing P0, open P1, facing P1.
    policy = [Fraction(p) for key in (0, 2, 1, 3) for p in blocks[key]]
    gap = best_response_gap(game, policy)
    mbb = gap * 500 / Fraction(blind)
    certificate = report["independent_br"]
    if certificate.get("verdict") != "certified" or certificate.get("converged") is not True:
        raise ValueError("native certificate unavailable")
    native = certificate["exploitability_mbb_per_game"]
    if not math.isfinite(native) or native < 0:
        raise ValueError("invalid native exploitability")
    error = abs(float(mbb) - native)
    passed = math.isclose(float(mbb), native, rel_tol=1e-9, abs_tol=1e-6)
    return {"schema": "pe-delta-frozen-policy-audit/v1", "passed": passed,
            "legal_pairs": len(pairs), "nashconv_chips": str(gap),
            "exploitability_mbb_per_game": float(mbb), "native_mbb_per_game": native,
            "absolute_error_mbb": error, "absolute_tolerance_mbb": 1e-6,
            "relative_tolerance": 1e-9, "scope": "declared fixed-bet finite river game"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="CLI JSON with --include-frozen-policy")
    args = parser.parse_args()
    try:
        result = audit(json.loads(args.report.read_text(encoding="utf-8")))
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(2, f"frozen policy audit: {error}\n")
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
