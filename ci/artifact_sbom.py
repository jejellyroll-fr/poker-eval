#!/usr/bin/env python3
"""Create a conservative SPDX 2.3 SBOM from a built ZIP or tar artifact.

This inventories the bytes in the archive. It deliberately does not infer a
component's license from the containing project or archive metadata.
"""

import argparse
import hashlib
import json
import posixpath
import tarfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from pathlib import PurePosixPath


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def archive_files(path):
    """Return (name, bytes, file_type, comment) for archived files and links."""
    path = Path(path)
    result = []
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            for item in archive.infolist():
                if item.is_dir():
                    continue
                mode = item.external_attr >> 16
                entry_type = mode & 0o170000
                if entry_type == 0o120000:
                    result.append((item.filename, archive.read(item), "OTHER", "Symbolic link target"))
                elif entry_type in (0, 0o100000):
                    result.append((item.filename, archive.read(item), None, None))
                else:
                    raise ValueError(f"unsupported archive entry: {item.filename}")
    elif tarfile.is_tarfile(path):
        with tarfile.open(path, "r:*") as archive:
            for item in archive.getmembers():
                if item.isdir():
                    continue
                if item.issym() or item.islnk():
                    result.append((item.name, item.linkname.encode("utf-8"), "OTHER", f"Archive {item.type!r} target"))
                    continue
                if not item.isfile():
                    raise ValueError(f"unsupported archive entry: {item.name}")
                stream = archive.extractfile(item)
                if stream is None:
                    raise ValueError(f"could not read archive entry: {item.name}")
                result.append((item.name, stream.read(), None, None))
    else:
        raise ValueError("artifact must be a ZIP or tar archive")
    if not result:
        raise ValueError("artifact contains no regular files")
    names = [name for name, *_ in result]
    if len(names) != len(set(names)):
        raise ValueError("artifact contains duplicate file paths")
    return sorted(result)


def make_sbom(artifact, package_name=None, created=None, require_notices=False):
    artifact = Path(artifact)
    payload = artifact.read_bytes()
    package_name = package_name or artifact.name
    created = created or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    entries = archive_files(artifact)
    if require_notices:
        present = {PurePosixPath(name).name for name, *_ in entries}
        missing = {"LICENSE", "LICENCE", "THIRD_PARTY_NOTICES.md"} - present
        if missing:
            raise ValueError("artifact is missing required license/notice files: " + ", ".join(sorted(missing)))
    package_id = "SPDXRef-Package"
    files = []
    relationships = [{
        "spdxElementId": "SPDXRef-DOCUMENT",
        "relationshipType": "DESCRIBES",
        "relatedSpdxElement": package_id,
    }]
    for index, (name, content, file_type, comment) in enumerate(entries):
        while name.startswith("./"):
            name = name[2:]
        if name.startswith("/") or ".." in name.split("/"):
            raise ValueError(f"unsafe archive path: {name}")
        file_id = f"SPDXRef-File-{index}"
        file_record = {
            "fileName": "./" + posixpath.normpath(name),
            "SPDXID": file_id,
            "checksums": [
                {"algorithm": "SHA1", "checksumValue": hashlib.sha1(content).hexdigest()},
                {"algorithm": "SHA256", "checksumValue": sha256(content)},
            ],
            "licenseConcluded": "NOASSERTION",
            "licenseInfoInFiles": ["NOASSERTION"],
            "copyrightText": "NOASSERTION",
        }
        if file_type:
            file_record["fileTypes"] = [file_type]
            file_record["comment"] = comment
        files.append(file_record)
        relationships.append({
            "spdxElementId": package_id,
            "relationshipType": "CONTAINS",
            "relatedSpdxElement": file_id,
        })
    digest = sha256(payload)
    return {
        "spdxVersion": "SPDX-2.3",
        "dataLicense": "CC0-1.0",
        "SPDXID": "SPDXRef-DOCUMENT",
        "name": package_name + " artifact SBOM",
        "documentNamespace": f"https://github.com/jejellyroll-fr/poker-eval/spdx/artifacts/{digest}",
        "creationInfo": {
            "creators": ["Tool: ci/artifact_sbom.py"],
            "created": created,
            "comment": "Archive-content inventory. NOASSERTION means file license and copyright review is unresolved.",
        },
        "packages": [{
            "name": package_name,
            "SPDXID": package_id,
            "downloadLocation": "NOASSERTION",
            "filesAnalyzed": True,
            "checksums": [{"algorithm": "SHA256", "checksumValue": digest}],
            "licenseConcluded": "NOASSERTION",
            "licenseDeclared": "NOASSERTION",
            "copyrightText": "NOASSERTION",
        }],
        "files": files,
        "relationships": relationships,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path, help="built wheel, source archive, or tar package")
    parser.add_argument("--output", type=Path, required=True, help="SPDX JSON output path")
    parser.add_argument("--name", help="package name in the SBOM (defaults to archive filename)")
    parser.add_argument("--require-notices", action="store_true", help="require both license texts and third-party notices in the archive")
    args = parser.parse_args()
    sbom = make_sbom(args.artifact, args.name, require_notices=args.require_notices)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(sbom, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote SPDX 2.3 SBOM for {args.artifact}: {len(sbom['files'])} archive files, licenses unresolved.")


if __name__ == "__main__":
    main()
