#!/usr/bin/env python3
"""Verify that built release archives contain all required licensing notices."""

import argparse
from pathlib import Path

if __package__:
    from .artifact_sbom import make_sbom
else:
    from artifact_sbom import make_sbom


ARCHIVE_SUFFIXES = (".tar.gz", ".zip", ".whl", ".deb")


def find_assets(paths):
    assets = set()
    for path in map(Path, paths):
        if path.is_file():
            assets.add(path)
        elif path.is_dir():
            assets.update(
                candidate for candidate in path.rglob("*")
                if candidate.is_file() and candidate.name.endswith(ARCHIVE_SUFFIXES)
            )
        else:
            raise ValueError(f"release asset path does not exist: {path}")
    if not assets:
        raise ValueError("no release archives found to verify")
    return sorted(assets)


def verify_assets(paths, notice_root=None):
    assets = find_assets(paths)
    for asset in assets:
        # Wheels use their own dist-info/licenses directory. Native release
        # packages place project notices under share/licenses/poker-eval.
        prefix = ("share/licenses/poker-eval"
                  if notice_root is not None and asset.suffix.lower() != ".whl" else None)
        make_sbom(asset, require_notices=True, notice_root=notice_root,
                  notice_prefix=prefix, normalize_notice_newlines=notice_root is not None)
        print(f"Verified required license and notice files in {asset}")
    return assets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path, help="release files or directories to inspect")
    parser.add_argument("--notice-root", type=Path,
                        help="compare project notices with the reference files in this directory")
    args = parser.parse_args()
    verify_assets(args.paths, args.notice_root)


if __name__ == "__main__":
    main()
