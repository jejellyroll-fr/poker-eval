#!/usr/bin/env python3
"""Exercise the actual macOS release packaging step without publishing."""

import hashlib
import json
from pathlib import Path
import platform
import subprocess  # nosec B404  # nosemgrep
import sys
import tarfile
import tempfile

from ci.rehearse_linux_release import package, release_step


def main():
    if sys.platform != "darwin" or platform.machine() not in ("arm64", "x86_64"):
        raise SystemExit("a native macOS runner is required")
    root = Path.cwd()
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()  # nosec B603, B607  # nosemgrep
    tag = "candidate-" + sha
    archive = root / f"poker-eval-{tag}-macos.tar.gz"
    if archive.exists() or (root / "release_pkg").exists():
        raise SystemExit("release output already exists; use a clean candidate checkout")
    with tempfile.TemporaryDirectory() as tmp:
        result = package(release_step(root, "macos.tar.gz"), root, tag, Path(tmp) / "release.env", "macOS")
        if result.returncode:
            raise SystemExit(result.stdout + result.stderr)
    subprocess.run([sys.executable, "ci/verify_release_native.py", str(archive),  # nosec B603  # nosemgrep
                    "--require-portable-macos"], cwd=root, check=True)
    with tarfile.open(archive, "r:gz") as stream:
        members = sorted(m.name for m in stream if m.isfile() or m.issym())
    evidence = {"candidate_sha": sha, "platform": platform.platform(),
                "architecture": platform.machine(), "archive": archive.name,
                "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
                "members": members, "portable_macos_dependencies": "passed", "runtime_provenance": "passed",
                "extracted_binary": "pokenum passed"}
    output = root / f"macos-release-evidence-{platform.machine()}.json"
    output.write_text(json.dumps(evidence, indent=2) + "\n")
    print(json.dumps({k: v for k, v in evidence.items() if k != "members"}, indent=2))


if __name__ == "__main__":
    main()
