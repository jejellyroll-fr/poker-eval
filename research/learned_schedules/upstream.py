"""Load the pinned MIT-licensed upstream solver for isolated experiments."""

import importlib
import io
import shutil
import subprocess  # nosec B404
import sys
import tarfile
import tempfile
import types
from pathlib import Path

from .provider import UPSTREAM_COMMIT

_isolated_checkout = None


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
    global _isolated_checkout
    root = Path(checkout).resolve()
    git = shutil.which("git")
    if not git:
        raise ValueError("git is required to verify the pinned checkout")
    command = [str(Path(git).resolve()), "--no-replace-objects", "-C", str(root)]
    # nosemgrep
    commit = subprocess.check_output(command + ["rev-parse", "HEAD"], text=True).strip()  # nosec B603
    if commit != UPSTREAM_COMMIT:
        raise ValueError("upstream checkout does not match the pinned commit")
    if any(name == "ddcfr" or name.startswith("ddcfr.") for name in sys.modules):
        raise ValueError("run the upstream adapter in a fresh process")
    if _isolated_checkout is not None:
        raise ValueError("run the upstream adapter in a fresh process")
    # Import only files from the pinned commit. Untracked and ignored files in
    # the supplied working tree never enter the Python import path.
    # nosemgrep
    archive = subprocess.check_output(command + ["archive", "--format=tar", UPSTREAM_COMMIT])  # nosec B603
    _isolated_checkout = tempfile.TemporaryDirectory(prefix="pe-ddcfr-")
    with tarfile.open(fileobj=io.BytesIO(archive)) as source:
        source.extractall(_isolated_checkout.name, filter="data")
    root = Path(_isolated_checkout.name)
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


def verified_checkout():
    if _isolated_checkout is None:
        raise ValueError("load the pinned solver first")
    return Path(_isolated_checkout.name)
