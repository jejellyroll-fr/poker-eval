"""Tests for the pinned SDL2 install used by the macOS GUI build."""

import hashlib
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
ACTION = ROOT / ".github" / "actions" / "setup-sdl2-macos"
WORKFLOW = ROOT / ".github" / "workflows" / "gui-build.yml"
VERSION = "9.8.7"

needs_macos = pytest.mark.skipif(
    platform.system() != "Darwin" or shutil.which("clang") is None,
    reason="needs hdiutil, lipo and clang",
)


def test_gui_workflow_does_not_use_homebrew():
    text = WORKFLOW.read_text(encoding="utf-8")
    code = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
    assert not any(re.search(r"\bbrew\s", line) for line in code)
    assert "uses: ./.github/actions/setup-sdl2-macos" in text


def test_action_pins_version_and_digest():
    text = (ACTION / "action.yml").read_text(encoding="utf-8")
    assert re.search(r"default: '2\.\d+\.\d+'", text)
    assert re.search(r"default: '[0-9a-f]{64}'", text)
    script = (ACTION / "install.sh").read_text(encoding="utf-8")
    assert "https://github.com/libsdl-org/SDL/releases/download/" in script


def build_image(tmp_path, *, arch=None, licence=True):
    """Pack a stand-in SDL2.framework the way the upstream disk image does."""
    root = tmp_path / "root"
    version_dir = root / "SDL2.framework" / "Versions" / "A"
    (version_dir / "Headers").mkdir(parents=True)
    major, minor, patch = VERSION.split(".")
    (version_dir / "Headers" / "SDL_version.h").write_text(
        f"#define SDL_MAJOR_VERSION   {major}\n"
        f"#define SDL_MINOR_VERSION   {minor}\n"
        f"#define SDL_PATCHLEVEL      {patch}\n",
        encoding="utf-8",
    )
    source = tmp_path / "stub.c"
    source.write_text("int stub(void) { return 0; }\n", encoding="utf-8")
    subprocess.run(
        ["clang", "-dynamiclib", "-arch", arch or platform.machine(),
         "-o", str(version_dir / "SDL2"), str(source)],
        check=True,
    )
    framework = root / "SDL2.framework"
    os.symlink("A", framework / "Versions" / "Current")
    for name in ("SDL2", "Headers"):
        os.symlink(f"Versions/Current/{name}", framework / name)
    if licence:
        (root / "License.txt").write_text("stand-in licence\n", encoding="utf-8")
    image = tmp_path / "SDL2.dmg"
    subprocess.run(
        ["hdiutil", "create", "-quiet", "-fs", "HFS+", "-volname", "SDL2",
         "-srcfolder", str(root), str(image)],
        check=True,
    )
    return image


def install(tmp_path, image, *, digest=None, version=VERSION):
    env_file = tmp_path / "github_env"
    env = dict(
        os.environ,
        SDL2_VERSION=version,
        SDL2_SHA256=digest or hashlib.sha256(image.read_bytes()).hexdigest(),
        SDL2_URL=image.as_uri(),
        SDL2_PREFIX=str(tmp_path / "prefix"),
        GITHUB_ENV=str(env_file),
    )
    result = subprocess.run(
        ["bash", str(ACTION / "install.sh")],
        env=env, capture_output=True, text=True, check=False,
    )
    return result, env_file


@needs_macos
def test_install_succeeds_and_exports_prefix(tmp_path):
    result, env_file = install(tmp_path, build_image(tmp_path))
    assert result.returncode == 0, result.stderr
    prefix = tmp_path / "prefix"
    assert (prefix / "SDL2.framework" / "SDL2").is_symlink()
    assert (prefix / "License.txt").is_file()
    assert f"CMAKE_PREFIX_PATH={prefix}\n" in env_file.read_text(encoding="utf-8")


@needs_macos
@pytest.mark.parametrize(
    "image_options, install_options, message",
    [
        ({}, {"digest": "0" * 64}, "SHA-256 mismatch"),
        ({}, {"version": "9.8.8"}, "version mismatch"),
        ({"licence": False}, {}, "License.txt is missing"),
        ({"arch": "other"}, {}, "slice in SDL2.framework"),
    ],
)
def test_install_rejects_bad_image(tmp_path, image_options, install_options, message):
    if image_options.get("arch") == "other":
        image_options = {"arch": "x86_64" if platform.machine() == "arm64" else "arm64"}
    result, env_file = install(
        tmp_path, build_image(tmp_path, **image_options), **install_options
    )
    assert result.returncode != 0
    assert message in result.stderr
    assert not env_file.exists()
    assert not (tmp_path / "prefix").exists()
