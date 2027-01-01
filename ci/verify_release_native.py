#!/usr/bin/env python3
"""Run the packaged pokenum on its target platform (or via an emulator)."""
import argparse
import os
import re
import sys
from pathlib import Path, PurePosixPath
import subprocess  # nosec B404  # nosemgrep
import tarfile
import tempfile
import zipfile

if __package__:
    from .macos_runtime_provenance import verify_archive as verify_macos_provenance
else:
    from macos_runtime_provenance import verify_archive as verify_macos_provenance

ARGS = ["-h", "As", "Ah", "-", "Kc", "Kd", "--", "2c", "4d", "7h", "9s", "Jc"]


def read_members(archive, include_binaries=False):
    binary_name = "bin/pokenum.exe" if archive.suffix == ".zip" else "bin/pokenum"
    files = {}

    def add(name, data):
        if name in files:
            raise ValueError(f"duplicate archive member {name}")
        files[name] = data

    def wanted(name):
        path = PurePosixPath(name)
        return (include_binaries and len(path.parts) == 2 and path.parts[0] == "bin") or str(path) == binary_name or (
            len(path.parts) == 2 and path.parts[0] == "lib" and
            (path.name.endswith((".dll", ".dylib")) or ".so" in path.name)
        )

    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as z:
            for member in z.infolist():
                if not member.is_dir() and wanted(member.filename):
                    add(str(PurePosixPath(member.filename)), z.read(member))
    else:
        with tarfile.open(archive, "r:gz") as t:
            for member in t:
                if member.isfile() and wanted(member.name):
                    with t.extractfile(member) as f:
                        add(str(PurePosixPath(member.name)), f.read())
    if binary_name not in files:
        raise ValueError(f"missing {binary_name} in {archive}")
    return binary_name, files


def verify_elf_archive(binary, libdir):
    """Check project DT_NEEDED entries even for cross-architecture binaries."""
    libraries = list(libdir.glob("*.so*")) if libdir.exists() else []
    available = {path.name for path in libraries}
    for path in [binary, *libraries]:
        # Fixed inspection command on files extracted into a private directory.
        result = subprocess.run(["readelf", "-d", str(path)], capture_output=True,  # nosec B603, B607  # nosemgrep
                                text=True, timeout=30, check=True)
        for needed in re.findall(r"Shared library: \[(libpoker[^\]]+)\]", result.stdout):
            if needed not in available:
                raise ValueError(f"project library missing from archive: {needed}")


def verify_linux_dependencies(binary, libdir, env):
    """Reject project libraries resolved outside the extracted archive."""
    result = subprocess.run(["ldd", str(binary)], capture_output=True, text=True,  # nosec B603, B607  # nosemgrep
                            timeout=30, env=env, check=False)
    output = result.stdout + result.stderr
    if result.returncode:
        if "not a dynamic executable" in output:
            return
        raise ValueError(f"cannot inspect native dependencies: {output}")
    for line in output.splitlines():
        if "not found" in line:
            raise ValueError(f"missing native dependency: {line.strip()}")
        match = re.match(r"\s*(libpoker[^\s]*)\s*=>\s*(\S+)", line)
        if match:
            resolved = Path(match.group(2)).resolve()
            if not resolved.is_file() or resolved.parent != libdir.resolve():
                raise ValueError(f"project library outside archive: {line.strip()}")


def macos_dependency_issues(output, image, binary, libdir):
    """Find non-system dependencies that cannot resolve inside the archive."""
    issues = []
    for line in output.splitlines()[1:]:
        dependency = line.strip().split(" (", 1)[0]
        if dependency.startswith(("/usr/lib/", "/System/Library/")):
            continue
        if dependency.startswith("@rpath/"):
            target = libdir / dependency.removeprefix("@rpath/")
        elif dependency.startswith("@loader_path/"):
            target = image.parent / dependency.removeprefix("@loader_path/")
        elif dependency.startswith("@executable_path/"):
            target = binary.parent / dependency.removeprefix("@executable_path/")
        else:
            issues.append(dependency)
            continue
        if not target.is_file() or not target.resolve().is_relative_to(libdir.parent.resolve()):
            issues.append(dependency)
    return issues


def verify(archive, runner=(), require_portable_macos=False):
    if require_portable_macos and sys.platform != "darwin":
        raise ValueError("portable macOS verification requires macOS and otool")
    if require_portable_macos:
        verify_macos_provenance(archive)
    name, files = read_members(archive, include_binaries=require_portable_macos)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for relative, data in files.items():
            dest = root / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        binary = root / name
        binary.chmod(0o755)
        env = os.environ.copy()
        for key in ("PATH", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
            env[key] = str(root / "lib") + os.pathsep + env.get(key, "")
        for key in ("LD_PRELOAD", "LD_AUDIT"):
            env.pop(key, None)
        if require_portable_macos:
            problems = []
            images = [root / name for name in sorted(files)]
            for image in images:
                with image.open("rb") as stream:
                    magic = stream.read(4)
                if magic not in (
                    b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe", b"\xfe\xed\xfa\xcf",
                    b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca",
                    b"\xca\xfe\xba\xbf", b"\xbf\xba\xfe\xca",
                ):
                    raise ValueError(f"unrecognized Mach-O image: {image.name}")
                result = subprocess.run(["otool", "-L", str(image)], capture_output=True,  # nosec B603, B607  # nosemgrep
                                        text=True, timeout=30, check=True)
                problems.extend(f"{image.name}: {dep}" for dep in
                                macos_dependency_issues(result.stdout, image, binary, root / "lib"))
            if problems:
                raise ValueError("nonportable macOS dependencies: " + "; ".join(sorted(set(problems))))
        if sys.platform.startswith("linux"):
            verify_elf_archive(binary, root / "lib")
            if not runner:
                verify_linux_dependencies(binary, root / "lib", env)
        # The release workflow supplies the optional emulator; no shell is used.
        result = subprocess.run([*runner, str(binary), *ARGS], capture_output=True,  # nosec B603, B607  # nosemgrep
                                text=True, timeout=30, check=True, env=env)
        if "Holdem Hi:" not in result.stdout or "1.000" not in result.stdout:
            raise ValueError(f"unexpected {name} output: {result.stdout!r}")
        print(result.stdout)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--runner", action="append", default=[],
                        help="emulator command or argument, repeat for each")
    parser.add_argument("--require-portable-macos", action="store_true",
                        help="reject non-system dependencies outside the archive on macOS")
    args = parser.parse_args()
    verify(args.archive, args.runner, args.require_portable_macos)
