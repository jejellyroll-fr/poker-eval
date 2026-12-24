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
    assert 'url="${SDL2_URL:-https://github.com/libsdl-org/$asset}"' in script
    assert 'asset="SDL/releases/download/' in script
    assert 'asset="sdl2-compat/releases/download/' in script


def build_image(tmp_path, *, arch=None, licence="License.txt", sdl3_arch=None):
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
        (root / licence).write_text("stand-in licence\n", encoding="utf-8")
    if sdl3_arch:
        sdl3_dir = version_dir / "Frameworks" / "SDL3.framework" / "Versions" / "A"
        sdl3_dir.mkdir(parents=True)
        subprocess.run(
            ["clang", "-dynamiclib", "-arch", sdl3_arch,
             "-o", str(sdl3_dir / "SDL3"), str(source)],
            check=True,
        )
    image = tmp_path / "SDL2.dmg"
    subprocess.run(
        ["hdiutil", "create", "-quiet", "-fs", "HFS+", "-volname", "SDL2",
         "-srcfolder", str(root), str(image)],
        check=True,
    )
    return image


def install(tmp_path, image, *, digest=None, version=VERSION, flavor="sdl2"):
    env_file = tmp_path / "github_env"
    env = dict(
        os.environ,
        SDL2_FLAVOR=flavor,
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
        ({"licence": None}, {}, "License.txt is missing"),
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


SMOKE = ROOT / "scripts" / "ci" / "gui_launch_smoke.sh"


@pytest.mark.skipif(os.name != "posix", reason="needs POSIX signals")
@pytest.mark.parametrize(
    "body, succeeds, message",
    [
        ("trap 'exit 0' TERM\nwhile :; do sleep 0.1; done\n", True, "quit cleanly"),
        ("exit 0\n", False, "exited during startup"),
        ("trap '' TERM\nwhile :; do sleep 0.1; done\n", False, "did not quit"),
        ("trap 'exit 3' TERM\nwhile :; do sleep 0.1; done\n", False, ""),
    ],
)
def test_launch_smoke(tmp_path, body, succeeds, message):
    binary = tmp_path / "gui"
    binary.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    binary.chmod(0o755)
    env = dict(
        os.environ,
        RUNNER_TEMP=str(tmp_path),
        PE_SMOKE_STARTUP_SECONDS="1",
        PE_SMOKE_QUIT_SECONDS="2",
    )
    result = subprocess.run(
        ["bash", str(SMOKE), str(binary)],
        env=env, capture_output=True, text=True, check=False, timeout=30,
    )
    assert (result.returncode == 0) is succeeds, result.stdout + result.stderr
    assert message in result.stdout


def test_sdl2_compat_is_covered_outside_pull_requests():
    text = (ROOT / ".github" / "workflows" / "macos-arm64.yml").read_text(
        encoding="utf-8"
    )
    steps = re.split(r"\n    - name: ", text)
    for name in (
        "Install SDL2 (Homebrew bottles)",
        "Build GUI against sdl2-compat",
        "Headless launch smoke (sdl2-compat)",
    ):
        step = next(part for part in steps if part.startswith(name))
        assert "if: github.event_name != 'pull_request'" in step
    assert "brew install --force-bottle $deps sdl2" in text


OTHER_ARCH = "x86_64" if platform.machine() == "arm64" else "arm64"


@needs_macos
def test_compat_install_does_not_replace_the_sdl2_prefix(tmp_path):
    image = build_image(tmp_path, licence="LICENSE.txt", sdl3_arch=platform.machine())
    result, env_file = install(tmp_path, image, flavor="sdl2-compat")
    assert result.returncode == 0, result.stderr
    exported = env_file.read_text(encoding="utf-8")
    assert exported == f"PE_SDL2_COMPAT_PREFIX={tmp_path / 'prefix'}\n"


@needs_macos
@pytest.mark.parametrize(
    "sdl3_arch, message",
    [(None, "embedded SDL3.framework is missing"), (OTHER_ARCH, "slice in SDL3")],
)
def test_compat_install_requires_sdl3(tmp_path, sdl3_arch, message):
    image = build_image(tmp_path, licence="LICENSE.txt", sdl3_arch=sdl3_arch)
    result, env_file = install(tmp_path, image, flavor="sdl2-compat")
    assert result.returncode != 0
    assert message in result.stderr
    assert not env_file.exists()


@needs_macos
@pytest.mark.parametrize("load_it", [True, False])
def test_launch_smoke_requires_a_runtime_library(tmp_path, load_it):
    """A program that opens its library at run time, as sdl2-compat does."""
    (tmp_path / "lib.c").write_text("int stub(void) { return 0; }\n", encoding="utf-8")
    library = tmp_path / "libstub.dylib"
    subprocess.run(
        ["clang", "-dynamiclib", "-o", str(library), str(tmp_path / "lib.c")],
        check=True,
    )
    (tmp_path / "gui.c").write_text(
        "#include <dlfcn.h>\n#include <signal.h>\n#include <stdlib.h>\n"
        "#include <unistd.h>\n"
        "static void quit(int s) { (void)s; _exit(0); }\n"
        "int main(void) { signal(SIGTERM, quit);\n"
        + (f'  if (!dlopen("{library}", RTLD_NOW)) return 1;\n' if load_it else "")
        + "  for (;;) pause(); }\n",
        encoding="utf-8",
    )
    binary = tmp_path / "gui"
    subprocess.run(["clang", "-o", str(binary), str(tmp_path / "gui.c")], check=True)
    env = dict(
        os.environ,
        RUNNER_TEMP=str(tmp_path),
        PE_SMOKE_STARTUP_SECONDS="2",
        PE_SMOKE_REQUIRE_LIBRARY=str(library),
    )
    result = subprocess.run(
        ["bash", str(SMOKE), str(binary)],
        env=env, capture_output=True, text=True, check=False, timeout=60,
    )
    assert (result.returncode == 0) is load_it, result.stdout + result.stderr
    assert ("never loaded" in result.stdout) is not load_it


def test_sdl2_compat_is_checked_on_pull_requests():
    text = WORKFLOW.read_text(encoding="utf-8")
    steps = re.split(r"\n      - name: ", text)
    for name in (
        "Install sdl2-compat and SDL3 (macOS)",
        "Build GUI against sdl2-compat (macOS)",
        "Headless launch smoke (sdl2-compat)",
    ):
        step = next(part for part in steps if part.startswith(name))
        assert "if: runner.os == 'macOS'\n" in step
    assert re.search(r"flavor: sdl2-compat\n.*\n\s+sha256: '[0-9a-f]{64}'", text)
    assert "PE_SMOKE_REQUIRE_LIBRARY=" in text
