"""Exercise the persistent utility adapter through the existing solver v3."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pypokereval
from research.persistent_side_games.__main__ import load_fixture
from research.persistent_side_games.adapter import build_port

state, rules, actions, policy, metadata = load_fixture(
    ROOT / "research/persistent_side_games/fixtures/three_player_v1.json"
)
for horizon, best in ((0, 1), (metadata["horizon"], 0)):
    port, campaign, _ = build_port(state, rules, actions, policy, horizon, metadata["id"])
    solver = pypokereval.solver_v3_create(
        campaign["game"]["root"], port, players=state.players, combos=1,
        max_iterations=200, expected_infosets=1, expected_actions=2,
    )
    pypokereval.solver_v3_run(solver)
    progress = pypokereval.solver_v3_progress(solver)
    assert progress["complete"] == 1
    strategy = pypokereval.solver_v3_strategy(solver, 0)
    assert strategy[best] > 0.95, (horizon, strategy)
print("persistent side-game solver v3: OK")
