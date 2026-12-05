"""Offline command adapter for building, verifying, and rendering bundles."""

from __future__ import annotations

import argparse
import sys

from .adapter import load_inputs, load_native_inputs, read_bundle, write_json
from .domain import BundleError, build_bundle, verify_bundle
from .render import render_template


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="build a verified offline bundle")
    build.add_argument("--input", required=True)
    build.add_argument("--output", required=True)
    native = commands.add_parser("build-native", help="build directly from native solver and rule outputs")
    native.add_argument("--source-report", required=True)
    native.add_argument("--analysis-rows", required=True)
    native.add_argument("--rule-report", required=True)
    native.add_argument("--rule-rows", required=True)
    native.add_argument("--feature-schema-revision", required=True)
    native.add_argument("--holdout-description", default="not_declared")
    native.add_argument("--output", required=True)
    verify = commands.add_parser("verify", help="verify schema, evidence, and digest")
    verify.add_argument("--bundle", required=True)
    render = commands.add_parser("render", help="render a deterministic report")
    render.add_argument("--bundle", required=True)
    render.add_argument("--profile", choices=("one_page_summary", "detailed_study_guide"),
                        default="one_page_summary")
    render.add_argument("--output", default="-")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "build":
            bundle = build_bundle(load_inputs(args.input))
            verify_bundle(bundle)
            write_json(bundle, args.output)
            return 0
        if args.command == "build-native":
            inputs = load_native_inputs(
                args.source_report, args.analysis_rows, args.rule_report,
                args.rule_rows, feature_schema_revision=args.feature_schema_revision,
                holdout_description=args.holdout_description,
            )
            bundle = build_bundle(inputs)
            verify_bundle(bundle)
            write_json(bundle, args.output)
            return 0
        bundle = read_bundle(args.bundle)
        verify_bundle(bundle)
        if args.command == "verify":
            print(f"verified {bundle['bundle_sha256']}")
            return 0
        rendered = render_template(bundle, args.profile)
        if args.output == "-":
            sys.stdout.write(rendered)
        else:
            with open(args.output, "w", encoding="utf-8", newline="\n") as output:
                output.write(rendered)
        return 0
    except (BundleError, OSError, ValueError, TypeError, KeyError) as error:
        print(f"strategy-knowledge: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
