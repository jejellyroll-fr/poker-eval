"""Run the declared offline fixture and emit one-hand and persistent values."""

import argparse
import json
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from .adapter import build_port
from .model import Outcome, Rules, State, WinnerPlayerPolicy


def load_fixture(path):
    raw = json.loads(Path(path).read_text(encoding="utf-8"), parse_float=Decimal)
    if raw["schema"] != "pe-side-game-fixture/v1":
        raise ValueError("unsupported fixture schema")
    r, s, p = raw["rules"], raw["state"], raw["future_policy"]
    rules = Rules(Fraction(r["penalty"]), Fraction(r["chip_to_utility"]), r["unit"])
    state = State(s["players"], tuple(s["seats"]), frozenset(s["marked"]), s["hand"])
    actions = {name: tuple(Outcome(tuple(o["winners"]), tuple(map(Fraction, o["chips"])),
                                   Fraction(o["probability"])) for o in outcomes)
               for name, outcomes in raw["actions"].items()}
    policy = WinnerPlayerPolicy(p["winner_player"])
    return state, rules, actions, policy, {**p, "context_parts": raw.get("context_parts", {})}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    state, rules, actions, policy, metadata = load_fixture(args.fixture)
    reports = {}
    for horizon in (0, metadata["horizon"]):
        _, _, report = build_port(state, rules, actions, policy, horizon, metadata["id"],
                                  context_parts=metadata["context_parts"])
        reports[str(horizon)] = report
    print(json.dumps(reports, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
