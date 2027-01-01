#!/usr/bin/env python3
"""Relocate packaged Mach-O dependencies and include supported runtime notices."""

import argparse
import os
import json
import re
from pathlib import Path
import shutil
import subprocess  # nosec B404

if __package__:
    from .macos_runtime_provenance import MANIFEST, digest, runtime_spec, write_manifest
else:
    from macos_runtime_provenance import MANIFEST, digest, runtime_spec, write_manifest


SYSTEM_PREFIXES = ("/usr/lib/", "/System/Library/")
MAGICS = {
    b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe", b"\xfe\xed\xfa\xcf",
    b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca",
    b"\xca\xfe\xba\xbf", b"\xbf\xba\xfe\xca",
}


def run(*args):
    # Only these fixed macOS inspection and signing tools may be executed.
    if not args or args[0] not in {"otool", "install_name_tool", "codesign"}:
        raise ValueError("unsupported macOS tool")
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=60).stdout  # nosec B603  # nosemgrep


def is_macho(path):
    with path.open("rb") as stream:
        return stream.read(4) in MAGICS


def dependencies(output):
    return [line.strip().split(" (", 1)[0] for line in output.splitlines()[1:] if line.strip()]


def minimum_macos_versions(output):
    versions = []
    for command in re.split(r"(?m)^Load command \d+\s*$", output):
        if re.search(r"\bcmd LC_BUILD_VERSION\b", command):
            if not re.search(r"\bplatform (?:1|MACOS)\b", command):
                raise ValueError("non-macOS Mach-O build version")
            match = re.search(r"\bminos (\d+(?:\.\d+){0,2})", command)
        elif re.search(r"\bcmd LC_VERSION_MIN_MACOSX\b", command):
            match = re.search(r"\bversion (\d+(?:\.\d+){0,2})", command)
        else:
            continue
        if not match:
            raise ValueError("missing macOS deployment version")
        parts = tuple(map(int, match.group(1).split(".")))
        versions.append(parts + (0,) * (3 - len(parts)))
    if not versions:
        raise ValueError("missing macOS deployment version")
    return versions


def minimum_macos_version(path):
    return max(minimum_macos_versions(run("otool", "-l", str(path))))


def dylib_id(path):
    lines = run("otool", "-D", str(path)).splitlines()
    return lines[1].strip() if len(lines) > 1 else None


def runtime_notice(source, package):
    spec = runtime_spec(source.name)
    if not spec:
        raise ValueError(f"unsupported external runtime: {source}")
    formula, notices = spec
    resolved = source.resolve(strict=True)
    prefix = resolved.parent.parent
    candidates = [prefix / name for name in notices if (prefix / name).is_file()]
    if len(candidates) != len(notices):
        raise ValueError(f"missing {formula} license files beside {resolved}")
    destination = package / "share/licenses" / formula
    destination.mkdir(parents=True, exist_ok=True)
    for notice in candidates:
        target = destination / notice.name
        if target.exists() and target.read_bytes() != notice.read_bytes():
            raise ValueError(f"conflicting runtime notices: {target}")
        shutil.copy2(notice, target)
    return formula, [destination / notice.name for notice in candidates]


def bundle(package):
    package = package.resolve()
    lib = package / "lib"
    if not (package / "bin").is_dir() or not lib.is_dir():
        raise ValueError("package must contain bin and lib directories")
    pending = []
    for directory in (package / "bin", lib):
        for path in sorted(directory.iterdir()):
            if path.is_file() and not path.is_symlink() and is_macho(path):
                pending.append(path)
    if not pending:
        raise ValueError("no Mach-O images found")
    deployment = minimum_macos_version(package / "bin/pokenum")
    copied = {}
    manifest_path = package / MANIFEST
    records = json.loads(manifest_path.read_text())["runtimes"] if manifest_path.exists() else []
    seen = set()
    while pending:
        image = pending.pop()
        if image in seen:
            continue
        seen.add(image)
        if minimum_macos_version(image) > deployment:
            raise ValueError(f"{image} requires a newer macOS than the packaged pokenum")
        identity = dylib_id(image) if image.suffix == ".dylib" else None
        changes = []
        for dependency in dict.fromkeys(dependencies(run("otool", "-L", str(image)))):
            if dependency == identity or dependency.startswith(SYSTEM_PREFIXES):
                continue
            if dependency.startswith("@rpath/"):
                target = lib / dependency.removeprefix("@rpath/")
            elif dependency.startswith("@loader_path/"):
                target = image.parent / dependency.removeprefix("@loader_path/")
            elif dependency.startswith("@executable_path/"):
                target = package / "bin" / dependency.removeprefix("@executable_path/")
            elif dependency.startswith("/"):
                source = Path(dependency)
                if dependency not in copied:
                    if not source.is_file():
                        raise ValueError(f"missing external dependency: {dependency}")
                    target = lib / source.name
                    if target.exists():
                        raise ValueError(f"runtime destination collision: {target}")
                    formula, notices = runtime_notice(source, package)
                    records.append({
                        "path": target.relative_to(package).as_posix(),
                        "formula": formula,
                        "source_sha256": digest(source.read_bytes()),
                        "notices": {notice.relative_to(package).as_posix(): digest(notice.read_bytes())
                                    for notice in notices},
                    })
                    shutil.copy2(source, target)
                    target.chmod(target.stat().st_mode | 0o200)
                    copied[dependency] = target
                    pending.append(target)
                target = copied[dependency]
            else:
                raise ValueError(f"unsupported dependency in {image}: {dependency}")
            target = target.resolve(strict=True)
            if not target.is_relative_to(package):
                raise ValueError(f"dependency escapes package: {dependency}")
            relative = os.path.relpath(target, image.parent)
            replacement = "@loader_path/" + relative
            if dependency != replacement:
                changes.extend(("-change", dependency, replacement))
        if identity and not identity.startswith("@rpath/"):
            changes.extend(("-id", "@rpath/" + image.name))
        if changes:
            run("install_name_tool", *changes, str(image))
            # Editing load commands invalidates the original signature on arm64.
            run("codesign", "--force", "--sign", "-", str(image))
    if copied:
        # Relocation and signing change the bytes distributed in the archive.
        for record in records:
            record["sha256"] = digest((package / record["path"]).read_bytes())
        write_manifest(package, records)
    return len(copied)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    args = parser.parse_args()
    print(f"Bundled {bundle(args.package)} macOS runtime libraries")
