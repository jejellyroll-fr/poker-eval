#!/usr/bin/env python3
"""Report Syft-declared dependency licenses as unreviewed research leads."""

import argparse
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "docs/governance/research-image-license-leads.json"


LIMITATIONS = [
    "License fields are observations copied from Syft SPDX package records; they are not independently verified license conclusions.",
    "Package manifests and metadata may be incomplete, inaccurate, or different from the license of every shipped file.",
    "This report does not determine compatibility, redistribution obligations, copyright ownership, or whether a dependency is conveyed.",
]


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def make_report(sbom_paths):
    sources = []
    packages = []
    for path in sorted(map(Path, sbom_paths), key=lambda item: item.name):
        document = json.loads(path.read_text(encoding="utf-8"))
        image = path.name.removesuffix(".spdx.json")
        observed_packages = document.get("packages", [])
        sources.append({
            "image": image,
            "sbom_file": path.name,
            "sha256": sha256(path),
            "package_count": len(observed_packages),
            "packages_with_scanner_license_value": sum(
                package.get("licenseDeclared") not in (None, "NOASSERTION")
                for package in observed_packages
            ),
        })
        for package in observed_packages:
            packages.append({
                "image": image,
                "sbom_file": path.name,
                "spdx_id": package.get("SPDXID"),
                "name": package.get("name"),
                "version": package.get("versionInfo"),
                "scanner_reported_license": (
                    package.get("licenseDeclared")
                    if package.get("licenseDeclared") not in (None, "NOASSERTION")
                    else None
                ),
                "review_status": "unreviewed",
                "owner": "maintainers",
                "remediation": (
                    "Verify the package's upstream license and notices, exact shipped files, "
                    "version, dependency path, and redistribution role before recording a conclusion."
                ),
            })
    if not sources:
        raise ValueError("at least one SPDX package inventory is required")
    return {
        "schema_version": 1,
        "status": "scanner_license_leads_unreviewed",
        "source_sboms": sources,
        "package_observations": packages,
        "limitations": LIMITATIONS,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sboms", nargs="+", type=Path, help="Syft SPDX 2.3 package inventories")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="JSON report path")
    parser.add_argument("--check", action="store_true", help="fail if the committed report is stale")
    args = parser.parse_args()
    report = make_report(args.sboms)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    rendered = json.dumps(report, indent=2) + "\n"
    if args.check:
        if not args.output.is_file() or args.output.read_text(encoding="utf-8") != rendered:
            print("Research image license-leads report is stale; regenerate it with --output.")
            return 1
        print("Research image license-leads report matches its source SBOMs.")
        return 0
    args.output.write_text(rendered, encoding="utf-8")
    print(f"Wrote {len(report['package_observations'])} unreviewed package license leads from {len(report['source_sboms'])} SBOM(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
