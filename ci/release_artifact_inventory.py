#!/usr/bin/env python3
"""Snapshot public GitHub release assets as distribution inventory evidence."""

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


API_ROOT = "https://api.github.com/repos"


def normalize_releases(releases):
    normalized = []
    for release in releases:
        assets = [
            {
                "name": asset["name"],
                "size_bytes": asset.get("size"),
                "content_type": asset.get("content_type"),
                "sha256": (
                    (asset.get("digest") or "").removeprefix("sha256:") or None
                ),
                "download_url": asset.get("browser_download_url"),
            }
            for asset in release.get("assets", [])
        ]
        normalized.append({
            "tag": release.get("tag_name") or None,
            "name": release.get("name"),
            "state": "draft" if release.get("draft") else "published",
            "prerelease": bool(release.get("prerelease")),
            "created_at": release.get("created_at"),
            "published_at": release.get("published_at"),
            "target_commitish": release.get("target_commitish"),
            "url": release.get("html_url"),
            "asset_count": len(assets),
            "asset_bytes": sum(asset.get("size_bytes") or 0 for asset in assets),
            "assets": assets,
        })
    return normalized


def fetch_releases(repository):
    page = 1
    releases = []
    while True:
        request = Request(
            f"{API_ROOT}/{repository}/releases?per_page=100&page={page}",
            headers={
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "poker-eval-release-inventory",
            },
        )
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        with urlopen(request, timeout=30) as response:
            batch = json.load(response)
        if not batch:
            break
        releases.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return releases


def make_inventory(repository, releases, created=None):
    normalized = normalize_releases(releases)
    published = [release for release in normalized if release["state"] == "published"]
    return {
        "schema_version": 1,
        "repository": repository,
        "snapshot_created": created or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "evidence_source": "GitHub Releases API asset metadata",
        "limitation": (
            "This records published/draft asset names, sizes, URLs and API-provided SHA256 digests. "
            "A null digest means GitHub did not provide one; this snapshot does not inspect artifact contents or determine licenses."
        ),
        "release_count": len(normalized),
        "published_release_count": len(published),
        "draft_release_count": len(normalized) - len(published),
        "published_asset_count": sum(release["asset_count"] for release in published),
        "all_asset_count": sum(release["asset_count"] for release in normalized),
        "published_asset_bytes": sum(release["asset_bytes"] for release in published),
        "all_asset_bytes": sum(release["asset_bytes"] for release in normalized),
        "releases": normalized,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", default="jejellyroll-fr/poker-eval")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    inventory = make_inventory(args.repository, fetch_releases(args.repository))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(inventory, indent=2) + "\n", encoding="utf-8")
    print(
        f"Recorded {inventory['published_asset_count']} published and "
        f"{inventory['all_asset_count'] - inventory['published_asset_count']} draft release assets."
    )


if __name__ == "__main__":
    try:
        main()
    except (OSError, HTTPError, URLError, KeyError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Could not snapshot GitHub release assets: {exc}")
