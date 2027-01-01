"""Record and verify the provenance of bundled macOS runtime files."""

import hashlib
import json
from pathlib import PurePosixPath
import re
import tarfile

MANIFEST = "share/runtime-provenance.json"
RUNTIMES = (
    (re.compile(r"libomp(?:\.\d+)*\.dylib$"), "libomp", ("LICENSE.TXT",)),
    (re.compile(r"libzstd(?:\.\d+)*\.dylib$"), "zstd", ("LICENSE", "COPYING")),
    (re.compile(r"libSDL2(?:-2(?:\.\d+)*)?\.dylib$"), "sdl2", ("LICENSE.txt",)),
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def runtime_spec(name):
    for pattern, formula, notices in RUNTIMES:
        if pattern.fullmatch(name):
            return formula, notices
    return None


def write_manifest(package, records):
    path = package / MANIFEST
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema": 1, "runtimes": sorted(records, key=lambda r: r["path"])},
                               indent=2, sort_keys=True) + "\n", encoding="utf-8")


def verify_archive(archive):
    """Check bundled runtime and notice hashes without extracting the archive."""
    with tarfile.open(archive, "r:gz") as tar:
        members = {}
        for member in tar:
            name = str(PurePosixPath(member.name))
            if name in members:
                raise ValueError(f"duplicate archive member: {name}")
            members[name] = member

        def read(name):
            member = members.get(name)
            if not member or not member.isfile():
                raise ValueError(f"missing regular archive file: {name}")
            with tar.extractfile(member) as stream:
                return stream.read()

        libraries = {name for name in members if len(PurePosixPath(name).parts) == 2
                     and PurePosixPath(name).parts[0] == "lib"
                     and runtime_spec(PurePosixPath(name).name)}
        if MANIFEST not in members:
            if libraries:
                raise ValueError("bundled runtimes lack provenance manifest")
            return
        try:
            manifest = json.loads(read(MANIFEST))
            if manifest["schema"] != 1 or not isinstance(manifest["runtimes"], list):
                raise ValueError("unsupported runtime provenance schema")
            seen = set()
            for record in manifest["runtimes"]:
                path = record["path"]
                parts = PurePosixPath(path).parts
                if len(parts) != 2 or parts[0] != "lib" or path != "/".join(parts):
                    raise ValueError("invalid runtime path")
                spec = runtime_spec(parts[1])
                if not spec or path in seen or record["formula"] != spec[0]:
                    raise ValueError("invalid or duplicate runtime record")
                seen.add(path)
                if not re.fullmatch(r"[0-9a-f]{64}", record["source_sha256"]):
                    raise ValueError("invalid source digest")
                if digest(read(path)) != record["sha256"]:
                    raise ValueError(f"runtime digest mismatch: {path}")
                expected = {f"share/licenses/{spec[0]}/{notice}" for notice in spec[1]}
                notices = record["notices"]
                if not isinstance(notices, dict) or set(notices) != expected:
                    raise ValueError(f"invalid notices for {path}")
                for notice, checksum in notices.items():
                    if digest(read(notice)) != checksum:
                        raise ValueError(f"notice digest mismatch: {notice}")
            if seen != libraries:
                raise ValueError("runtime provenance does not cover bundled libraries")
        except (KeyError, TypeError, json.JSONDecodeError) as error:
            raise ValueError("invalid runtime provenance manifest") from error
