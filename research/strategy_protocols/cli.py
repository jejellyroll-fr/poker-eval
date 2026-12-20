"""Command-line adapter for composed multi-street strategy protocols."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from .adapter import load_protocol, load_source_policy, read_json, write_json
from .domain import (
    ProtocolError,
    build_pareto_report,
    default_oracle_policy,
    evaluate_protocol,
    resolve_action,
    verify_pareto_report,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    verify = commands.add_parser("verify", help="verify a sealed protocol artifact")
    verify.add_argument("--protocol", required=True)
    resolve = commands.add_parser("resolve", help="resolve one stage deterministically")
    resolve.add_argument("--protocol", required=True)
    resolve.add_argument("--stage", required=True)
    features = resolve.add_mutually_exclusive_group(required=True)
    features.add_argument("--features-json")
    features.add_argument("--features-file")
    evaluate = commands.add_parser(
        "evaluate", help="evaluate composed policy and matched ablations on the exact oracle")
    evaluate.add_argument("--protocol", required=True)
    evaluate.add_argument("--source-policy")
    evaluate.add_argument("--output", default="-")
    pareto = commands.add_parser(
        "pareto", help="build the complexity/EV Pareto report with held-out split")
    pareto.add_argument("--output", default="-")
    return parser


def _write_or_print(document: Any, output: str) -> None:
    if output == "-":
        json.dump(document, sys.stdout, indent=2, sort_keys=True,
                  ensure_ascii=False)
        sys.stdout.write("\n")
    else:
        write_json(document, output)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "verify":
            protocol = load_protocol(args.protocol)
            print(f"verified {protocol.protocol_sha256}")
            return 0
        if args.command == "resolve":
            protocol = load_protocol(args.protocol)
            if args.features_json is not None:
                features = json.loads(args.features_json)
            else:
                features = read_json(args.features_file, "features")
            resolution = resolve_action(protocol, args.stage, features)
            document = {
                "stage_id": resolution.stage_id,
                "decision": resolution.decision,
                "action": resolution.action,
                "rule_precedence": resolution.rule_precedence,
            }
            _write_or_print(document, "-")
            return 0
        if args.command == "evaluate":
            protocol = load_protocol(args.protocol)
            source = (load_source_policy(args.source_policy)
                      if args.source_policy else default_oracle_policy())
            report = evaluate_protocol(protocol, source)
            _write_or_print(report, args.output)
            return 0
        report = build_pareto_report()
        verify_pareto_report(report)
        _write_or_print(report, args.output)
        return 0
    except (ProtocolError, OSError, ValueError, TypeError, KeyError) as error:
        print(f"strategy-protocols: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
