#!/usr/bin/env python3
"""Run the pinned FPDB equity adapter against an installed candidate wheel."""

import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import logging
import platform
import re
import sys
import types
import zipfile
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

FPDB_REVISION = "f994fa512a4af6fda0c33a08413096a0b6d0c197"
FPDB_EQUITY_SHA256 = "d88d7e86c50e50fa67846d920cbb7fdd4f6c079f00e6797b50483945eb130110"


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def load_fpdb(path):
    if sha256(path.read_bytes()) != FPDB_EQUITY_SHA256:
        raise ValueError("FPDB equity source differs from the pinned revision")
    # Only the logging dependency is replaced. The equity module is unmodified.
    package = types.ModuleType("fpdb_3_legacy")
    package.__path__ = []
    logger = types.ModuleType("fpdb_3_legacy.loggingFpdb")
    logger.get_logger = logging.getLogger
    sys.modules[package.__name__] = package
    sys.modules[logger.__name__] = logger
    spec = importlib.util.spec_from_file_location("fpdb_3_legacy.equity", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def cards(text):
    return tuple(text[i:i + 2] for i in range(0, len(text), 2))


def run(fpdb_path, wheel, candidate_sha):
    if not re.fullmatch(r"[0-9a-f]{40}", candidate_sha):
        raise ValueError("candidate SHA must be a full lowercase Git commit ID")
    import pokereval
    import pypokereval
    extension = Path(pypokereval.__file__)
    wrapper = Path(pokereval.__file__)
    with zipfile.ZipFile(wheel) as archive:
        wrappers = [name for name in archive.namelist() if Path(name).name == "pokereval.py"]
        if len(wrappers) != 1 or sha256(archive.read(wrappers[0])) != sha256(wrapper.read_bytes()):
            raise ValueError("loaded wrapper does not match the candidate wheel")
        matches = [name for name in archive.namelist() if name.endswith("/pypokereval.so")
                   or name == "pypokereval.so"]
        if len(matches) != 1 or sha256(archive.read(matches[0])) != sha256(extension.read_bytes()):
            raise ValueError("loaded extension does not match the candidate wheel")
    fpdb = load_fpdb(fpdb_path)
    engine = fpdb.EquityEngine()
    if not engine.available:
        raise RuntimeError("FPDB cannot load the installed backend")
    exact = {}
    fixtures = [
        ("holdem", ["AsAd", "KsKh"], "2c4d7h9sJc", [1, 0]),
        ("omaha", ["AsAd2c3d", "KsKhQcJd"], "Ac7c8d9hTs", [0, 1]),
    ]
    for game, holes, board, expected in fixtures:
        result = engine.evaluate_exact(game, list(map(cards, holes)), cards(board))
        observed = [float(p.equity) for p in result.players]
        if observed != expected or not result.exhaustive:
            raise AssertionError(f"{game} exact result {observed}")
        exact[game] = observed
    extended_exact = {}
    for game, hero, villain, expected in (
        ("omaha5", "As5s9c9d7c", "KcKhQcQhJc", [0, 1]),
        ("omaha6", "As5s9c9d7c6c", "KcKhQcQhJcJh", [0, 1]),
        ("omaha5_8", "As5s9c9d7c", "KcKhQcQhJc", [.5, .5]),
    ):
        result = engine.evaluate_exact(game, list(map(cards, (hero, villain))), cards("2c3d4hKsKd"))
        observed = [float(p.equity) for p in result.players]
        if observed != expected or not result.exhaustive:
            raise AssertionError(f"{game} exact result {observed}")
        extended_exact[game] = observed
    for game in ("lowball27", "27_triple_draw"):
        result = fpdb.calculate_equity(game, [list(cards("As2d3c4h5s")), list(cards("KcKd3h4c6s"))])
        observed = [float(p.equity) for p in result.players]
        if observed != [1, 0]:
            raise AssertionError(f"{game} routing result {observed}")
        exact[game] = observed
    refusals = {}
    for label, game, holes, board in (
        ("unsupported_game", "omaha86", ["AsAd2c3d4c5c", "KsKhQcJd5d6d"], "Ac7c8d9hTs"),
        ("unknown_game", "unknown", ["AsAd", "KsKh"], "2c4d7h9sJc"),
        ("duplicate_card", "holdem", ["AsAd", "AsKh"], "2c4d7h9sJc"),
    ):
        try:
            engine.evaluate_exact(game, list(map(cards, holes)), cards(board))
        except (ValueError, RuntimeError) as exc:
            refusals[label] = type(exc).__name__
        else:
            raise AssertionError(f"FPDB accepted unsupported case {label}")
    ranges = [[fpdb.WeightedPocket(cards("AsAh7h5h"), Decimal(1)),
               fpdb.WeightedPocket(cards("8d8s2c2s"), Decimal(2))],
              [fpdb.WeightedPocket(cards("AsKsJdTd"), Decimal(1)),
               fpdb.WeightedPocket(cards("AdKc9h7s"), Decimal(2))]]
    expected = [float(Fraction(x)) for x in ("599/2664", "319/592", "1259/5328")]
    sampled = {}
    for seed in (89, 190, 291):
        result = engine.evaluate_weighted_range("omaha", cards("QsQc6s6h"), ranges,
                                                cards("3h6d8c"), iterations=40000, seed=seed)
        values = [float(p.equity) for p in result.players]
        if len(values) != 3 or any(abs(a - b) > .015 for a, b in zip(values, expected)):
            raise AssertionError(f"FPDB weighted seed {seed}: {values}")
        sampled[str(seed)] = values
    return {"schema": "pe-fpdb-candidate-trial/v1", "candidate_sha": candidate_sha,
            "wheel": wheel.name, "wheel_sha256": sha256(wheel.read_bytes()),
            "version": importlib.metadata.version("pypoker-eval"),
            "python": sys.version, "platform": platform.platform(),
            "wrapper_path": str(wrapper), "wrapper_sha256": sha256(wrapper.read_bytes()),
            "extension_path": str(extension),
            "extension_sha256": sha256(extension.read_bytes()),
            "fpdb_revision": FPDB_REVISION, "fpdb_equity_sha256": FPDB_EQUITY_SHA256,
            "exact": exact, "extended_exact": extended_exact, "refusals": refusals,
            "weighted_reference": expected, "weighted_samples": sampled,
            "sample_iterations": 40000, "sample_absolute_tolerance": .015,
            "scope": "isolated FPDB equity module with logging shim"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fpdb-equity", type=Path, required=True)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--candidate-sha", required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.fpdb_equity, args.wheel, args.candidate_sha), indent=2))


if __name__ == "__main__":
    main()
