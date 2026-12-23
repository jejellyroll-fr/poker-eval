"""Generate and certify a new versioned hybrid-policy artifact generation."""

from __future__ import annotations

import argparse
from pathlib import Path

from certify_hybrid_policy_discovery import certify
from hybrid_policy_discovery import (
    write_artifacts,
    write_registry_v2_hybrid_artifacts,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--registry-v2-dir", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--native-executable", type=Path, required=True)
    parser.add_argument(
        "--generation", choices=("v4", "v3", "refresh-v1-v2"), default="v4",
        help=("v4 writes a new immutable generation against current source inputs; "
              "v3 reproduces the prior corrected generation; "
              "refresh-v1-v2 explicitly rewrites the older historical directories"),
    )
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if args.generation in {"v3", "v4"}:
        historical_dir = args.output_root / f"hybrid-policy-discovery-{args.generation}"
        registry_dir = args.output_root / f"hybrid-policy-discovery-{args.generation}-registry-v2"
        write_artifacts(args.root, historical_dir, generation=args.generation)
        write_registry_v2_hybrid_artifacts(
            args.root, args.registry_v2_dir, registry_dir, generation=args.generation
        )
    else:
        historical_dir = args.output_root / "hybrid-policy-discovery-v1"
        registry_dir = args.output_root / "hybrid-policy-discovery-v2"
        write_artifacts(args.root, historical_dir, generation="v1")
        write_registry_v2_hybrid_artifacts(
            args.root, args.registry_v2_dir, registry_dir, generation="v2"
        )
    certify(args.root, historical_dir, args.native_executable, workers=args.workers)
    certify(args.root, registry_dir, args.native_executable, workers=args.workers)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
