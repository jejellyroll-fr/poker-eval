"""Bind installed-wheel evidence and an SPDX inventory to the same wheel."""
import argparse
import hashlib
import json
from pathlib import Path
import re

if __package__:
    from .artifact_sbom import archive_files, make_sbom
else:
    from artifact_sbom import archive_files, make_sbom


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def verify(wheel, sbom, evidence, notice_root):
    """Verify bytes and required notices without inferring file-level rights."""
    if (evidence.get("schema") != "pe-installed-candidate-evidence/v1" or evidence.get("passed") is not True
            or type(evidence.get("tests_run")) is not int or evidence["tests_run"] <= 0
            or evidence.get("failures") != [] or evidence.get("errors") != []):
        raise ValueError("successful installed evidence is required")
    revision = evidence.get("source_revision", "")
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("invalid source revision")
    digest = sha256(wheel.read_bytes())
    if evidence.get("wheel_sha256") != digest or evidence.get("wheel") != wheel.name:
        raise ValueError("installed evidence does not identify this wheel")
    # This also checks the wheel RECORD and the actual project notice bytes.
    expected = make_sbom(wheel, created="2026-01-01T00:00:00Z", require_notices=True,
                         notice_root=notice_root, normalize_notice_newlines=True)
    if sbom.get("spdxVersion") != "SPDX-2.3" or sbom.get("documentNamespace") != expected["documentNamespace"]:
        raise ValueError("SBOM does not identify this wheel")
    if sbom.get("packages") != expected["packages"]:
        raise ValueError("SBOM package metadata differs from wheel")
    # Require the complete generated file records, including conservative
    # NOASSERTION license and copyright fields. Order in SPDX arrays is free.
    def indexed(rows):
        result = {}
        for row in rows:
            name = row["fileName"]
            if name in result:
                raise ValueError("duplicate SBOM file")
            result[name] = row
        return result

    if indexed(sbom.get("files", [])) != indexed(expected["files"]):
        raise ValueError("SBOM files differ from wheel")
    if sorted(sbom.get("relationships", []), key=lambda r: json.dumps(r, sort_keys=True)) != sorted(
            expected["relationships"], key=lambda r: json.dumps(r, sort_keys=True)):
        raise ValueError("SBOM relationships differ from wheel")
    entries = archive_files(wheel)
    loaded = evidence.get("loaded_modules", {})
    if set(loaded) != {"pokereval", "pypokereval"}:
        raise ValueError("missing installed module evidence")
    for module, record in loaded.items():
        name = Path(record["path"]).name
        valid = (name == "pokereval.py" if module == "pokereval" else
                 re.fullmatch(r"pypokereval(?:\.[A-Za-z0-9_-]+)*\.(?:so|pyd)", name))
        if not valid:
            raise ValueError("invalid installed module name")
        matches = [data for path, data, kind, _ in entries if Path(path).name == name and kind is None]
        if len(matches) != 1 or sha256(matches[0]) != record.get("sha256"):
            raise ValueError("installed module differs from wheel")
    return {"schema": "pe-candidate-sbom-verification/v1", "source_revision": revision,
            "wheel_sha256": digest, "spdx_files": len(expected["files"]),
            "wheel_record_verified": True, "notices_verified": True,
            "installed_modules_verified": True, "license_rights_reviewed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--sbom", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--notice-root", type=Path, required=True)
    args = parser.parse_args()
    result = verify(args.wheel, json.loads(args.sbom.read_text()),
                    json.loads(args.evidence.read_text()), args.notice_root)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
