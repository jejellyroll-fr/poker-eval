"""Offline CLI for generating and assessing EV-aware concept practice."""

from __future__ import annotations

import argparse
import sys

from .adapter import (
    create_assessment,
    create_comparison,
    create_plan,
    create_protocol,
    create_simulation,
)
from .domain import PracticeError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="create a deterministic exercise plan")
    plan.add_argument("--input", required=True)
    plan.add_argument("--output", required=True)
    plan.add_argument("--learner-output",
                      help="write the answer-free learner view for an assessment split")
    compare = commands.add_parser("compare", help="create equal-budget schedule plans")
    compare.add_argument("--input", required=True)
    compare.add_argument("--output", required=True)
    assessment = commands.add_parser("assess", help="score a supplied offline assessment")
    assessment.add_argument("--input", required=True)
    assessment.add_argument("--output", required=True)
    protocol = commands.add_parser("protocol", help="write the opt-in study protocol")
    protocol.add_argument("--output", required=True)
    simulate = commands.add_parser("simulate", help="simulate equal-budget schedule mechanics")
    simulate.add_argument("--input", required=True)
    simulate.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            result = create_plan(args.input, args.output, args.learner_output)
            print(f"wrote {len(result['exercises'])} exercises ({result['plan_sha256']})")
        elif args.command == "compare":
            result = create_comparison(args.input, args.output)
            print(f"wrote {len(result['plans'])} equal-budget plans ({result['comparison_sha256']})")
        elif args.command == "simulate":
            result = create_simulation(args.input, args.output)
            print(f"wrote schedule simulation for {len(result['policies'])} policies "
                  f"({result['simulation_sha256']})")
        elif args.command == "assess":
            result = create_assessment(args.input, args.output)
            print(f"wrote assessment with {result['responses_recorded']} responses")
        else:
            result = create_protocol(args.output)
            print(f"wrote study protocol ({result['protocol_sha256']})")
        return 0
    except (PracticeError, OSError) as error:
        print(f"strategy-practice: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
