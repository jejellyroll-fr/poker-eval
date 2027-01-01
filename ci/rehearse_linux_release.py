#!/usr/bin/env python3
"""Rehearse the actual Unix release step without publishing any assets."""
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess  # nosec B404  # nosemgrep
import sys
import tarfile
import tempfile

import yaml


def release_step(root, suffix="linux-x86_64.tar.gz"):
    workflow = yaml.safe_load((root / ".github/workflows/release.yml").read_text())
    steps = workflow["jobs"]["build-native"]["steps"]
    script = next(step["run"] for step in steps if step.get("name") == "Package (Unix)")
    script = script.replace("${{ matrix.asset_suffix }}", suffix)
    if "${{" in script:
        raise ValueError("unresolved release workflow expression")
    return script


def package(script, root, tag, env_file, runner_os=None, extra_env=None):
    env = os.environ.copy()
    env.update(RELEASE_TAG=tag, GITHUB_ENV=str(env_file))
    if runner_os is not None:
        env["RUNNER_OS"] = runner_os
    if extra_env is not None:
        env.update(extra_env)
    # Execute the checked-in release workflow itself, as CI does. No user input
    # is interpolated into the script and the negative control uses a private tree.
    return subprocess.run(["bash", "-e", "-o", "pipefail", "-c", script], cwd=root,  # nosec B602, B603, B607  # nosemgrep
                          env=env, text=True, capture_output=True, check=False)


def main():
    if sys.platform != "linux" or platform.machine() != "x86_64":
        raise SystemExit("Linux x86_64 is required for this evidence")
    root = Path.cwd()
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()  # nosec B603, B607  # nosemgrep
    tag = "candidate-" + sha
    archive = root / f"poker-eval-{tag}-linux-x86_64.tar.gz"
    if archive.exists() or (root / "release_pkg").exists():
        raise SystemExit("release output already exists; use a clean candidate checkout")
    script = release_step(root)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        result = package(script, root, tag, tmp / "positive.env")
        if result.returncode:
            raise SystemExit(result.stdout + result.stderr)
        subprocess.run([sys.executable, "ci/verify_release_native.py", str(archive)],  # nosec B603  # nosemgrep
                       cwd=root, check=True)
        # A compiler probe must not make an otherwise empty bin/ pass.
        negative = tmp / "negative"
        negative.mkdir()
        for name in ("include", "docs", "LICENSE", "LICENCE", "THIRD_PARTY_NOTICES.md"):
            (negative / name).symlink_to(root / name, target_is_directory=(root / name).is_dir())
        probe = negative / "build/CMakeFiles/probe"
        probe.parent.mkdir(parents=True)
        probe.write_text("#!/bin/sh\nexit 0\n")
        probe.chmod(0o755)
        (negative / "build/libprobe.a").write_bytes(b"synthetic library")
        failed = package(script, negative, tag, tmp / "negative.env")
        if failed.returncode == 0 or "release_pkg/bin is empty" not in failed.stderr:
            raise SystemExit("empty-bin negative control did not fail as expected")
    with tarfile.open(archive, "r:gz") as stream:
        members = sorted(m.name for m in stream if m.isfile() or m.issym())
    evidence = {"candidate_sha": sha, "platform": platform.platform(),
                "architecture": platform.machine(), "archive": archive.name,
                "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
                "members": members, "extracted_binary": "pokenum passed",
                "empty_bin_with_compiler_probe": "rejected"}
    (root / "linux-release-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    print(json.dumps({k: v for k, v in evidence.items() if k != "members"}, indent=2))
    print("\n".join(members))


if __name__ == "__main__":
    main()
