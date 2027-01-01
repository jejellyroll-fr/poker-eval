#!/usr/bin/env python3
"""Download and inspect published GitHub release assets for notices."""

import argparse
import hashlib
import json
import re
import urllib.request
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

if __package__:
    from .artifact_sbom import archive_files
    from .release_artifact_inventory import fetch_releases, make_inventory
else:
    from artifact_sbom import archive_files
    from release_artifact_inventory import fetch_releases, make_inventory


NOTICE_FILES = {"LICENSE", "LICENCE", "THIRD_PARTY_NOTICES.md"}
ALLOWED_ASSET_HOSTS = {
    "github.com",
    "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
}


def validate_asset_url(url):
    parsed = urlsplit(url)
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("release asset URL has an invalid port") from exc
    if (
        parsed.scheme != "https"
        or parsed.hostname not in ALLOWED_ASSET_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
    ):
        raise ValueError("release asset URL must use an allowed GitHub HTTPS host")
    return url


class GitHubAssetRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        validate_asset_url(new_url)
        return super().redirect_request(request, response, code, message, headers, new_url)


def local_asset_path(directory, tag, name):
    if Path(name).name != name:
        raise ValueError(f"release asset name is not a filename: {name}")
    safe_tag = re.sub(r"[^A-Za-z0-9._-]+", "_", tag or "untagged")
    return Path(directory) / f"{safe_tag}--{name}"


def download_asset(asset, destination):
    download_url = validate_asset_url(asset["download_url"])
    request = urllib.request.Request(
        download_url,
        headers={"User-Agent": "poker-eval-release-content-audit"},
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    opener = urllib.request.build_opener(GitHubAssetRedirectHandler)
    with opener.open(request, timeout=60) as response, destination.open("wb") as output:
        validate_asset_url(response.geturl())
        while chunk := response.read(1024 * 1024):
            output.write(chunk)
            digest.update(chunk)
            size += len(chunk)
    if asset.get("size_bytes") is not None and size != asset["size_bytes"]:
        raise ValueError(f"download size differs from GitHub metadata for {asset['name']}")
    return digest.hexdigest()


def wheel_metadata(path):
    if not path.name.endswith(".whl"):
        return None
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            if not name.endswith(".dist-info/METADATA"):
                continue
            text = archive.read(name).decode("utf-8", "replace")
            return {
                line.split(": ", 1)[0]: line.split(": ", 1)[1]
                for line in text.splitlines()
                if line.startswith(("Name: ", "Version: ", "License: ", "License-Expression: "))
            }
    return {}


def audit_asset(asset, path, digest):
    expected = asset.get("sha256")
    entries = archive_files(path)
    present = sorted({Path(name).name for name, *_ in entries} & NOTICE_FILES)
    if path.name.endswith(".whl"):
        kind = "wheel"
    elif path.suffix == ".deb":
        kind = "deb"
    elif path.name.endswith(".tar.gz"):
        kind = "tar"
    else:
        kind = "zip"
    record = {
        "name": asset["name"],
        "kind": kind,
        "size_bytes": path.stat().st_size,
        "content_type": asset.get("content_type"),
        "download_url": asset.get("download_url"),
        "sha256": digest,
        "api_sha256": expected,
        "api_digest_status": (
            "matched" if expected == digest else "not-provided" if expected is None else "mismatch"
        ),
        "file_count": len(entries),
        "license_notice_files": present,
        "missing_notice_files": sorted(NOTICE_FILES - set(present)),
    }
    metadata = wheel_metadata(path)
    if metadata is not None:
        record["wheel_metadata"] = metadata
    return record


def make_content_audit(repository, releases, asset_directory, created=None):
    inventory = make_inventory(repository, releases, created)
    asset_directory = Path(asset_directory)
    records = []
    for release in inventory["releases"]:
        if release["state"] != "published":
            continue
        for asset in release["assets"]:
            path = local_asset_path(asset_directory, release["tag"], asset["name"])
            digest = download_asset(asset, path)
            record = audit_asset(asset, path, digest)
            if record["api_digest_status"] == "mismatch":
                raise ValueError(f"download checksum differs from GitHub metadata for {asset['name']}")
            record["tag"] = release["tag"]
            records.append(record)

    notice_sets = Counter(",".join(record["license_notice_files"]) or "none" for record in records)
    summary = {
        "asset_count": len(records),
        "payloads_inspected": len(records),
        "zip_count": sum(record["kind"] == "zip" for record in records),
        "tar_count": sum(record["kind"] == "tar" for record in records),
        "wheel_count": sum(record["kind"] == "wheel" for record in records),
        "deb_count": sum(record["kind"] == "deb" for record in records),
        "api_digest_matched": sum(record["api_digest_status"] == "matched" for record in records),
        "api_digest_not_provided": sum(record["api_digest_status"] == "not-provided" for record in records),
        "api_digest_mismatches": sum(record["api_digest_status"] == "mismatch" for record in records),
        "all_three_notice_files": sum(not record["missing_notice_files"] for record in records),
        "archive_file_count": sum(record["file_count"] for record in records),
        "notice_file_sets": dict(notice_sets),
    }
    return {
        "schema_version": 1,
        "repository": repository,
        "inspected_at": created or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "inventory_snapshot": inventory["snapshot_created"],
        "method": (
            "Downloads every published ZIP, tar, wheel, and Debian package from its GitHub release URL; "
            "records archive member names, notice basenames, archive file counts, wheel license metadata, "
            "and SHA-256 verification against the GitHub API where a digest was provided. "
            "This is a presence and checksum audit, not a license determination."
        ),
        "summary": summary,
        "assets": records,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", default="jejellyroll-fr/poker-eval")
    parser.add_argument("--asset-directory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = make_content_audit(
        args.repository,
        fetch_releases(args.repository),
        args.asset_directory,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    summary = report["summary"]
    print(
        f"Inspected {summary['payloads_inspected']} published assets; "
        f"{summary['api_digest_matched']} API digests matched and "
        f"{summary['api_digest_not_provided']} were not supplied."
    )


if __name__ == "__main__":
    main()
