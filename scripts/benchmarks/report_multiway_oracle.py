"""Emit exact and installed-extension evidence for the issue 798 controls."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))

import pypokereval
from pokereval import PokerEval
from multiway_share_oracle import enumerate_shares
from test_python_multiway_oracle import BOARD, fixture, native_ranges


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-sha", required=True, help="Source revision used to build the wheel")
    parser.add_argument("--wheel", required=True, type=Path)
    args = parser.parse_args()
    pe = PokerEval()
    report = {"schema": "issue-798-multiway/v1", "source_sha": args.source_sha,
              "wheel_sha256": sha256(args.wheel), "extension_sha256": sha256(pypokereval.__file__),
              "python": platform.python_version(), "platform": platform.platform(),
              "machine": platform.machine(), "board": BOARD, "cases": {}}
    for game, size in (("holdem", 2), ("omaha", 4)):
        ranges = fixture(size)
        shares, evidence = enumerate_shares(ranges, BOARD, game)
        options = dict(board_card_strings=list(BOARD), num_board_cards_to_deal=2)
        exact = pe.calculate_range_equity(game, native_ranges(ranges), **options)
        multi = pe.calculate_multiway_equity(game, native_ranges(ranges), [100.] * 3, **options)
        samples = []
        for seed in (89, 177, 7351):
            sampled_options = dict(options, use_montecarlo=True, iterations=40000, seed=seed)
            sampled = pe.calculate_range_equity(game, native_ranges(ranges), **sampled_options)
            sampled_multi = pe.calculate_multiway_equity(game, native_ranges(ranges), [100.] * 3,
                                                        **sampled_options)
            samples.append({"seed": seed, "requested_iterations": 40000,
                            "range_info": sampled["info"], "range_eval": sampled["eval"],
                            "multiway_matchups": sampled_multi["matchups"],
                            "multiway_weighted_samples": sampled_multi["total_weighted_samples"],
                            "multiway_players": sampled_multi["players"]})
        report["cases"][game] = {"ranges": ranges, "oracle_shares": list(map(str, shares)),
                                 "assignments": evidence, "range_exact": exact,
                                 "multiway_exact": multi, "samples": samples}
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
