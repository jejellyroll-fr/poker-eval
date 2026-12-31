"""Load the pinned MIT-licensed upstream solver for isolated experiments."""

import importlib
import subprocess
import sys
import types
from pathlib import Path

from .provider import UPSTREAM_COMMIT


class QuietLogger:
    def record(self, *args, **kwargs):
        pass

    def dump(self, *args, **kwargs):
        pass


class GameConfig:
    def __init__(self, name):
        import pyspiel
        self.name = name
        self.game = pyspiel.load_game(name)

    def load_game(self):
        return self.game


def load_solvers(checkout):
    root = Path(checkout).resolve()
    commit = subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    if commit != UPSTREAM_COMMIT:
        raise ValueError("upstream checkout does not match the pinned commit")
    changes = subprocess.check_output(
        ["git", "-C", str(root), "status", "--porcelain", "--untracked-files=no"],
        text=True)
    if changes:
        raise ValueError("upstream checkout has tracked modifications")
    if any(name == "ddcfr" or name.startswith("ddcfr.") for name in sys.modules):
        raise ValueError("run the upstream adapter in a fresh process")
    sys.path.insert(0, str(root))
    # These imports are type-only in the solver. Avoid importing the upstream
    # training stack, which includes Ray, Gym, PyTorch and TensorBoard.
    game_pkg = types.ModuleType("ddcfr.game")
    game_pkg.__path__ = [str(root / "ddcfr/game")]
    config = types.ModuleType("ddcfr.game.game_config")
    config.GameConfig = GameConfig
    logger = types.ModuleType("ddcfr.utils.logger")
    logger.Logger = QuietLogger
    sys.modules[game_pkg.__name__] = game_pkg
    sys.modules[config.__name__] = config
    sys.modules[logger.__name__] = logger
    module = importlib.import_module("ddcfr.cfr")
    return module.DDCFRSolver, module.CFRPlusSolver
