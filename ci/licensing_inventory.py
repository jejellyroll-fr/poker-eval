#!/usr/bin/env python3
"""Report-only consistency checks for the reviewed licensing inventory."""

import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs/governance/copyright-provenance.json"


def load_manifest(path=MANIFEST):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schema_version") != 1 or not isinstance(data.get("records"), list):
        raise ValueError("unsupported or malformed provenance manifest")
    for record in data["records"]:
        if not record.get("id") or not record.get("paths"):
            raise ValueError("each record needs an id and at least one path")
        if record.get("review_status") == "reviewed" and not record.get("license_expression"):
            raise ValueError(f"reviewed record {record['id']} needs a license expression")
    return data


def tracked_paths():
    output = subprocess.check_output(
        ["git", "-C", str(ROOT), "ls-files", "-z"], text=False
    )
    return {p.decode("utf-8") for p in output.split(b"\0") if p}


def main():
    manifest = load_manifest()
    paths = tracked_paths()
    if "--write-inventory" in sys.argv:
        manifest["tracked_files"] = [
            {
                "path": path,
                "component": component_for(path),
                "review_status": "unreviewed",
                "license_expression": None,
                "evidence": [],
                "copyright_holders": [],
                "remediation": "Review file history, headers, origins, generated inputs, and distribution role.",
            }
            for path in sorted(paths)
        ]
        MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        print(f"Recorded {len(paths)} tracked paths as inventory scope; classifications remain unresolved.")
        return 0
    recorded = {item["path"] for item in manifest.get("tracked_files", [])}
    missing = sorted(paths - recorded)
    stale = sorted(recorded - paths)
    if missing or stale:
        print("REPORT ONLY: provenance inventory differs from the tracked file set")
        for path in missing[:30]:
            print(f"UNRECORDED {path}")
        for path in stale[:30]:
            print(f"NO_LONGER_TRACKED {path}")
        print(f"tracked={len(paths)} recorded={len(recorded)} new={len(missing)} stale={len(stale)}")
    else:
        print(f"Inventory covers all {len(paths)} tracked paths (license review status remains per manifest).")
    # This gate intentionally reports drift but never treats it as an approval
    # or fails CI until a reviewed baseline and exception process are adopted.
    return 0


def component_for(path):
    if path.startswith(("src/", "include/")):
        return "native-library"
    if path.startswith("bindings/"):
        return "bindings"
    if path.startswith("tests/"):
        return "tests-fixtures-submodules"
    if path.startswith("benchmarks/"):
        return "benchmarks-data"
    if path.startswith("research/") or path.startswith("notebooks/"):
        return "research-artifacts"
    if path.startswith(("docs/", "examples/")):
        return "documentation-examples"
    if path.startswith(("tools/", "ci/", "scripts/")):
        return "tools-ci-scripts"
    if path.startswith(".github/"):
        return "automation"
    return "build-packaging-repository-metadata"


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, json.JSONDecodeError, subprocess.CalledProcessError) as exc:
        print(f"REPORT ONLY: inventory check could not complete: {exc}")
        sys.exit(0)
