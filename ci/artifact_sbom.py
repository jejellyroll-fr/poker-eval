#!/usr/bin/env python3
"""Create a conservative SPDX 2.3 SBOM from ZIP, tar, or Debian artifacts.

This inventories the bytes in the archive. It deliberately does not infer a
component's license from the containing project or archive metadata.
"""

import argparse
import base64
import csv
import hashlib
import io
import json
import posixpath
import tarfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from pathlib import PurePosixPath


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def deb_data_archive(path):
    """Read the data.tar member from a Debian ar archive without extraction."""
    payload = Path(path).read_bytes()
    if not payload.startswith(b"!<arch>\n"):
        raise ValueError("invalid Debian package: missing ar archive signature")
    position = 8
    data_tar = None
    while position < len(payload):
        if len(payload) - position < 60:
            raise ValueError("invalid Debian package: truncated ar member header")
        header = payload[position:position + 60]
        if header[58:60] != b"`\n":
            raise ValueError("invalid Debian package: malformed ar member header")
        try:
            member_name = header[:16].decode("ascii").strip().rstrip("/")
            member_size = int(header[48:58].decode("ascii").strip())
        except (UnicodeDecodeError, ValueError) as exc:
            raise ValueError("invalid Debian package: malformed ar member metadata") from exc
        if member_size < 0:
            raise ValueError("invalid Debian package: negative ar member size")
        member_start = position + 60
        member_end = member_start + member_size
        if member_end > len(payload):
            raise ValueError("invalid Debian package: truncated ar member")
        if member_name == "data.tar" or member_name.startswith("data.tar."):
            if data_tar is not None:
                raise ValueError("invalid Debian package: duplicate data.tar members")
            data_tar = payload[member_start:member_end]
        position = member_end + (member_size & 1)
    if data_tar is None:
        raise ValueError("invalid Debian package: data.tar member not found")
    return io.BytesIO(data_tar)


def archive_files(path):
    """Return (name, bytes, file_type, comment) for archived files and links."""
    path = Path(path)
    result = []
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            for item in archive.infolist():
                # Windows PowerShell's Compress-Archive writes backslash
                # separators, including on directory entries.
                member_name = item.filename.replace("\\", "/")
                if item.is_dir() or member_name.endswith("/"):
                    continue
                mode = item.external_attr >> 16
                entry_type = mode & 0o170000
                if entry_type == 0o120000:
                    result.append((member_name, archive.read(item), "OTHER", "Symbolic link target"))
                elif entry_type in (0, 0o100000):
                    result.append((member_name, archive.read(item), None, None))
                else:
                    raise ValueError(f"unsupported archive entry: {item.filename}")
    elif tarfile.is_tarfile(path) or path.suffix == ".deb":
        if path.suffix == ".deb":
            archive_source = deb_data_archive(path)
        else:
            archive_source = path
        if isinstance(archive_source, io.BytesIO):
            archive_context = tarfile.open(fileobj=archive_source, mode="r:*")
        else:
            archive_context = tarfile.open(archive_source, "r:*")
        with archive_context as archive:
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
        raise ValueError("artifact must be a ZIP, tar archive, or Debian package")
    if not result:
        raise ValueError("artifact contains no regular files")
    canonical = []
    names = set()
    for name, content, kind, comment in result:
        # Validate before checking notices or emitting SPDX paths. Tar permits
        # names that are ambiguous on Windows, even when read on Unix.
        parts = name.split("/")
        if (not name or name.startswith("/") or "\\" in name or "\0" in name or
                ".." in parts or (parts[0].endswith(":"))):
            raise ValueError(f"unsafe archive path: {name}")
        normalized = posixpath.normpath(name)
        if normalized == "." or (len(normalized) >= 2 and normalized[0].isalpha() and normalized[1] == ":"):
            raise ValueError(f"unsafe archive path: {name}")
        if normalized in names:
            raise ValueError("artifact contains duplicate file paths")
        names.add(normalized)
        canonical.append((normalized, content, kind, comment))
    return sorted(canonical)


def canonical_entries(entries):
    """Reject ambiguous paths before assigning SPDX file identities."""
    normalized, seen = [], set()
    for name, content, kind, comment in entries:
        if (not name or name.startswith("/") or "\\" in name or
                ".." in name.split("/")):
            raise ValueError(f"unsafe archive path: {name}")
        canonical = posixpath.normpath(name)
        if (canonical == "." or (len(canonical) >= 2 and canonical[0].isalpha()
                                  and canonical[1] == ":")):
            raise ValueError(f"unsafe archive path: {name}")
        if canonical in seen:
            raise ValueError(f"duplicate normalized archive path: {canonical}")
        seen.add(canonical)
        normalized.append((canonical, content, kind, comment))
    return sorted(normalized)


def verify_wheel_record(path):
    """Verify the wheel's RECORD against every distributed file before SBOM creation."""
    with zipfile.ZipFile(path) as archive:
        files = {}
        for item in archive.infolist():
            name = item.filename
            if item.is_dir():
                continue
            if (not name or "\\" in name or "\0" in name or name.startswith("/") or
                    (len(name) >= 2 and name[0].isalpha() and name[1] == ":") or ".." in name.split("/") or
                    posixpath.normpath(name) != name or name in files):
                raise ValueError(f"invalid or duplicate wheel path: {name}")
            kind = (item.external_attr >> 16) & 0o170000
            if kind not in (0, 0o100000):
                raise ValueError(f"wheel entry is not a regular file: {name}")
            files[name] = archive.read(item)
    records = [name for name in files if name.count("/") == 1 and name.endswith(".dist-info/RECORD")]
    if len(records) != 1:
        raise ValueError("wheel must contain exactly one RECORD")
    record = records[0]
    try:
        rows = list(csv.reader(io.StringIO(files[record].decode("utf-8"), newline=""), strict=True))
    except (UnicodeDecodeError, csv.Error) as error:
        raise ValueError("invalid wheel RECORD") from error
    signatures = {record + ".jws", record + ".p7s"}
    seen = set()
    for row in rows:
        if len(row) != 3:
            raise ValueError("invalid wheel RECORD row")
        name, digest, size = row
        if name in seen or name not in files or name in signatures:
            raise ValueError(f"duplicate or unknown wheel RECORD entry: {name}")
        seen.add(name)
        if name == record:
            if digest or size:
                raise ValueError("wheel RECORD must not hash itself")
            continue
        algorithm, separator, encoded = digest.partition("=")
        if not separator or algorithm not in ("sha256", "sha384", "sha512"):
            raise ValueError(f"unsupported or missing wheel hash: {name}")
        actual = base64.urlsafe_b64encode(hashlib.new(algorithm, files[name]).digest()).rstrip(b"=").decode("ascii")
        if encoded != actual or size != str(len(files[name])):
            raise ValueError(f"wheel RECORD hash or size mismatch: {name}")
    if seen != set(files) - signatures:
        raise ValueError("wheel RECORD does not cover all distributed files")
    return len(seen) - 1


def make_sbom(artifact, package_name=None, created=None, require_notices=False, notice_root=None,
              normalize_notice_newlines=False, notice_prefix=None):
    artifact = Path(artifact)
    payload = artifact.read_bytes()
    package_name = package_name or artifact.name
    created = created or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    entries = canonical_entries(archive_files(artifact))
    wheel_files = verify_wheel_record(artifact) if artifact.suffix.lower() == ".whl" else None
    if notice_root is not None and wheel_files is not None and notice_prefix is None:
        roots = {PurePosixPath(name).parts[0] for name, *_ in entries
                 if len(PurePosixPath(name).parts) == 2 and name.endswith(".dist-info/RECORD")}
        if len(roots) != 1:
            raise ValueError("wheel must have exactly one metadata directory")
        notice_prefix = next(iter(roots)) + "/licenses"
    if normalize_notice_newlines and notice_root is None:
        raise ValueError("newline normalization requires a notice root")
    if notice_prefix is not None:
        prefix = PurePosixPath(notice_prefix)
        if notice_root is None or prefix.is_absolute() or not prefix.parts or ".." in prefix.parts:
            raise ValueError("notice prefix requires a root and a relative directory")
    if notice_root is not None:
        # Compare actual regular-file bytes with the declared reference set.
        # Presence alone cannot detect empty, stale, or substituted notices.
        notice_directory = None
        for required in ("LICENSE", "LICENCE", "THIRD_PARTY_NOTICES.md"):
            matches = [(name, content, kind) for name, content, kind, _ in entries
                       if PurePosixPath(name).name == required and
                       (notice_prefix is None or
                        (PurePosixPath(name).parent == prefix if wheel_files is not None else
                         PurePosixPath(name).parts[-len(prefix.parts)-1:-1] == prefix.parts))]
            if len(matches) != 1 or matches[0][2] is not None:
                raise ValueError(f"artifact must contain exactly one regular notice: {required}")
            if notice_prefix is not None:
                directory = PurePosixPath(matches[0][0]).parent
                if notice_directory is not None and directory != notice_directory:
                    raise ValueError("artifact project notices must share one directory")
                notice_directory = directory
            reference = (Path(notice_root) / required).read_bytes()
            observed = matches[0][1]
            if normalize_notice_newlines:
                reference = reference.replace(b"\r\n", b"\n")
                observed = observed.replace(b"\r\n", b"\n")
            if not reference or observed != reference:
                raise ValueError(f"artifact notice differs from reference: {required}")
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
        file_id = f"SPDXRef-File-{index}"
        file_record = {
            "fileName": "./" + posixpath.normpath(name),
            "SPDXID": file_id,
            "checksums": [
                # SPDX Tools 0.8.5 requires SHA1; usedforsecurity disables cryptographic use.
                {
                    "algorithm": "SHA1",
                    "checksumValue": hashlib.sha1(content, usedforsecurity=False).hexdigest(),  # nosemgrep
                },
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
            "comment": ("Archive-content inventory. NOASSERTION means file license and copyright review is unresolved."
                        + (f" Wheel RECORD verified for {wheel_files} files." if wheel_files is not None else "")),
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
    parser.add_argument("artifact", type=Path, help="built wheel, ZIP/tar archive, or Debian package")
    parser.add_argument("--output", type=Path, required=True, help="SPDX JSON output path")
    parser.add_argument("--name", help="package name in the SBOM (defaults to archive filename)")
    parser.add_argument("--require-notices", action="store_true", help="require both license texts and third-party notices in the archive")
    parser.add_argument("--notice-root", type=Path, help="compare required notices with reference files in this directory")
    parser.add_argument("--notice-prefix", help="restrict notice matching to this archive directory suffix")
    parser.add_argument("--normalize-notice-newlines", action="store_true",
                        help="allow CRLF/LF differences when comparing notice files")
    args = parser.parse_args()
    sbom = make_sbom(args.artifact, args.name, require_notices=args.require_notices,
                     notice_root=args.notice_root, normalize_notice_newlines=args.normalize_notice_newlines,
                     notice_prefix=args.notice_prefix)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(sbom, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote SPDX 2.3 SBOM for {args.artifact}: {len(sbom['files'])} archive files, licenses unresolved.")


if __name__ == "__main__":
    main()
