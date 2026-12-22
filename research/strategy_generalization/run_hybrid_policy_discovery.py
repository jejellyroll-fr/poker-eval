"""Regenerate, certify, and verify historical and registry-v2 hybrid matrices."""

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
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    historical_dir = args.output_root / "hybrid-policy-discovery-v1"
    canonical_dir = args.output_root / "hybrid-policy-discovery-v2"
    write_artifacts(args.root, historical_dir)
    write_registry_v2_hybrid_artifacts(
        args.root, args.registry_v2_dir, canonical_dir
    )
    certify(args.root, historical_dir, args.native_executable,
            workers=args.workers)
    certify(args.root, canonical_dir, args.native_executable,
            workers=args.workers)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
