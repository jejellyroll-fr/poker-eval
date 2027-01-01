"""Exercise a pinned local FPDB equity module against installed native wheels."""
import argparse
from decimal import Decimal
import hashlib
import importlib.util
import json
import logging
from pathlib import Path
import platform
import sys
import types

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))

import pypokereval
from multiway_extended_fixture import BOARD, extended_fixture
from multiway_share_oracle import enumerate_shares

FPDB_SHA256 = "d88d7e86c50e50fa67846d920cbb7fdd4f6c079f00e6797b50483945eb130110"
FPDB_REVISION = "f994fa512a4af6fda0c33a08413096a0b6d0c197"


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_fpdb(path):
    if sha256(path) != FPDB_SHA256:
        raise ValueError("FPDB source does not match the recorded revision")
    # The standalone equity module only needs FPDB logging from its package.
    package = types.ModuleType("fpdb_3_legacy")
    package.__path__ = []
    logging_module = types.ModuleType("fpdb_3_legacy.loggingFpdb")
    logging_module.get_logger = logging.getLogger
    sys.modules[package.__name__] = package
    sys.modules[logging_module.__name__] = logging_module
    spec = importlib.util.spec_from_file_location("fpdb_equity_trial", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fpdb-equity", type=Path, required=True)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--wheel", type=Path, required=True)
    args = parser.parse_args()
    fpdb = load_fpdb(args.fpdb_equity)
    engine = fpdb.EquityEngine(cache_size=0)
    report = {"schema": "issue-798-fpdb-extended/v1", "source_sha": args.source_sha,
              "wheel_sha256": sha256(args.wheel), "extension_sha256": sha256(pypokereval.__file__),
              "fpdb_revision": FPDB_REVISION, "fpdb_equity_sha256": FPDB_SHA256,
              "python": platform.python_version(), "platform": platform.platform(),
              "sample_tolerance": .025, "cases": {}}
    for fpdb_game, oracle_game, size in (("omaha5", "omaha5", 5),
                                          ("omaha5_8", "omaha85", 5),
                                          ("omaha6", "omaha6", 6)):
        for players in (3, 4):
            ranges, dead = extended_fixture(size, players)
            hero = ranges[0][0][0]
            # FPDB fixes the hero and removes opponent pockets containing hero cards.
            opponents = [[(h, w) for h, w in seat if set(h).isdisjoint(hero)] for seat in ranges[1:]]
            expected, evidence = enumerate_shares([[(hero, 1)], *opponents], BOARD, oracle_game, dead)
            weighted = [[fpdb.WeightedPocket(h, Decimal(w)) for h, w in seat] for seat in opponents]
            samples = []
            for seed in (89, 177, 7351):
                result = engine.evaluate_weighted_range(fpdb_game, hero, weighted, BOARD, dead=dead,
                                                        iterations=40000, seed=seed)
                shares = [float(p.equity) for p in result.players]
                assert all(abs(a - float(b)) <= .025 for a, b in zip(shares, expected)), (fpdb_game, players, shares, expected)
                samples.append({"seed": seed, "requested_iterations": 40000,
                                "samples": result.samples, "shares": shares})
            report["cases"][f"{fpdb_game}/{players}"] = {"hero": hero, "opponents": opponents,
                "dead": dead, "oracle_shares": list(map(str, expected)), "assignments": evidence,
                "samples": samples}
    report["omaha86"] = "FPDB revision does not expose a six-card high/low game."
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
