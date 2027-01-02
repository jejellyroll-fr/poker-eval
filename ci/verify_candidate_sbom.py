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
    digest = sha256(wheel.read_bytes())
    schema = evidence.get("schema")
    if schema == "pe-installed-candidate-evidence/v2":
        if __package__:
            from .collect_installed_candidate_evidence import MIN_TEST_CASES, REQUIRED_MODULES
        else:
            from collect_installed_candidate_evidence import MIN_TEST_CASES, REQUIRED_MODULES
        trial, probe, junit = evidence["trial"], evidence["probe"], evidence["junit"]
        revision = evidence.get("candidate_sha", "")
        binding = junit.get("binding", {})
        if (trial.get("schema") != "pe-fpdb-candidate-trial/v1"
                or trial.get("candidate_sha") != revision or trial.get("wheel_sha256") != digest
                or type(junit.get("test_cases")) is not int or junit["test_cases"] < MIN_TEST_CASES
                or junit.get("errors") != 0 or junit.get("failures") != 0
                or not all(junit.get("modules", {}).get(m, 0) > 0 for m in REQUIRED_MODULES)
                or binding.get("pytest_exit_code") != 0
                or binding.get("candidate_sha") != revision or binding.get("wheel_sha256") != digest
                or binding.get("junit_sha256") != junit.get("sha256") or not junit.get("sha256")
                or not re.fullmatch(r"[0-9a-f]{64}", str(trial.get("wrapper_sha256", "")))
                or binding.get("wrapper_sha256") != trial.get("wrapper_sha256")
                or binding.get("extension_sha256") != trial.get("extension_sha256")
                or binding.get("extension_path") != trial.get("extension_path")
                or binding.get("wrapper_path") != trial.get("wrapper_path")
                or probe.get("extension") != trial.get("extension_path")
                or probe.get("wrapper") != trial.get("wrapper_path")):
            raise ValueError("invalid collected installed evidence")
        loaded = {"pokereval": {"path": trial["wrapper_path"], "sha256": trial["wrapper_sha256"]},
                  "pypokereval": {"path": trial["extension_path"], "sha256": trial["extension_sha256"]}}
        if trial.get("wheel") != wheel.name:
            raise ValueError("installed evidence does not identify this wheel")
    elif schema == "pe-installed-candidate-evidence/v1":
        if (evidence.get("passed") is not True or type(evidence.get("tests_run")) is not int
                or evidence["tests_run"] <= 0 or evidence.get("failures") != []
                or evidence.get("errors") != []):
            raise ValueError("successful installed evidence is required")
        revision = evidence.get("source_revision", "")
        if evidence.get("wheel_sha256") != digest or evidence.get("wheel") != wheel.name:
            raise ValueError("installed evidence does not identify this wheel")
        loaded = evidence.get("loaded_modules", {})
    else:
        raise ValueError("unsupported installed evidence")
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("invalid source revision")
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
