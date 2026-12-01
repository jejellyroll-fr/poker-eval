"""Load and validate shared game fixtures for optional reference runners."""

import hashlib
import json
from pathlib import Path

import pyspiel


DEFAULT_FIXTURE = (
    Path(__file__).resolve().parents[1] / "fixtures" / "kuhn_poker_v1.json"
)


def load_game(game_name=None, fixture_path=None):
    """Return (game, fixture provenance), loading canonical Kuhn by default.

    An explicit game name other than Kuhn is supported without claiming the
    canonical fixture. When both a fixture and game name are supplied, their
    OpenSpiel names must match exactly.
    """
    fixture_file = Path(fixture_path) if fixture_path else None
    if fixture_file is None and game_name in (None, "kuhn_poker"):
        fixture_file = DEFAULT_FIXTURE

    manifest = None
    provenance = None
    if fixture_file is not None:
        raw = fixture_file.read_bytes()
        try:
            manifest = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError(f"invalid fixture manifest {fixture_file}: {error}") from error
        if "weighted_ranges" in manifest:
            raise ValueError(
                "weighted range fixtures are supported only by the sequence-form runner"
            )
        fixture_game = manifest.get("game", {}).get("open_spiel_name")
        if not isinstance(fixture_game, str) or not fixture_game:
            raise ValueError("fixture manifest must define game.open_spiel_name")
        if game_name is not None and game_name != fixture_game:
            raise ValueError(
                f"--game {game_name!r} does not match fixture game {fixture_game!r}"
            )
        game_name = fixture_game
        provenance = {
            "fixture_id": manifest.get("fixture_id"),
            "fixture_sha256": hashlib.sha256(raw).hexdigest(),
            "manifest": str(fixture_file),
            "source": manifest.get("game", {}).get("source"),
        }

    game_name = game_name or "kuhn_poker"
    game = pyspiel.load_game(game_name)
    game_type = game.get_type()
    if game.num_players() != 2:
        raise ValueError("reference fixtures require exactly two players")
    if game_type.dynamics != pyspiel.GameType.Dynamics.SEQUENTIAL:
        raise ValueError("reference fixtures require sequential dynamics")
    if game_type.utility != pyspiel.GameType.Utility.ZERO_SUM:
        raise ValueError("reference fixtures require zero-sum utility")
    if manifest is not None:
        declared_game = manifest.get("game", {})
        if declared_game.get("players") != game.num_players():
            raise ValueError("fixture player count does not match the loaded game")
        if declared_game.get("dynamics") != "sequential":
            raise ValueError("fixture must declare sequential dynamics")
        if declared_game.get("utility") != "zero_sum":
            raise ValueError("fixture must declare zero-sum utility")
        declared = manifest.get("fixture_id")
        if not isinstance(declared, str) or not declared:
            raise ValueError("fixture manifest must define fixture_id")
        return game, provenance
    return game, None
