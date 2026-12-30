"""Record installed PLO5/6 weighted multiway results against the rational oracle."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))

import pypokereval
from pokereval import PokerEval
from multiway_extended_fixture import BOARD, extended_fixture
from multiway_share_oracle import enumerate_shares
from test_python_multiway_oracle import native_ranges


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--wheel", type=Path, required=True)
    args = parser.parse_args()
    report = {"schema": "issue-798-extended/v1", "source_sha": args.source_sha,
              "wheel_sha256": sha256(args.wheel), "extension_sha256": sha256(pypokereval.__file__),
              "python": platform.python_version(), "platform": platform.platform(),
              "machine": platform.machine(), "board": BOARD, "sample_tolerance": .025, "cases": {}}
    pe = PokerEval()
    for game, size in (("omaha5", 5), ("omaha6", 6), ("omaha85", 5), ("omaha86", 6)):
        for players in (2, 3, 4):
            ranges, dead = extended_fixture(size, players)
            expected, evidence = enumerate_shares(ranges, BOARD, game, dead)
            options = dict(board_card_strings=list(BOARD), dead_card_strings=dead,
                           num_board_cards_to_deal=2)
            definitions = native_ranges(ranges)
            exact = pe.calculate_range_equity(game, definitions, **options)
            multi = pe.calculate_multiway_equity(game, definitions, [100.] * players, **options)
            for i, target in enumerate(expected):
                assert abs(exact["eval"][i]["ev"] - float(target)) < 1e-8
                assert abs(multi["players"][i]["equity"] - float(target)) < 1e-8
            samples = []
            for seed in (89, 177, 7351):
                sample_options = dict(options, use_montecarlo=True, iterations=40000, seed=seed)
                sampled = pe.calculate_range_equity(game, definitions, **sample_options)
                sampled_multi = pe.calculate_multiway_equity(game, definitions, [100.] * players, **sample_options)
                for i, target in enumerate(expected):
                    assert abs(sampled["eval"][i]["ev"] - float(target)) <= .025
                    assert abs(sampled_multi["players"][i]["equity"] - float(target)) <= .025
                samples.append({"seed": seed, "requested_iterations": 40000,
                                "range": sampled, "multiway": sampled_multi})
            report["cases"][f"{game}/{players}"] = {
                "ranges": ranges, "dead": dead, "oracle_shares": list(map(str, expected)),
                "assignments": evidence, "range_exact": exact, "multiway_exact": multi, "samples": samples}
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
