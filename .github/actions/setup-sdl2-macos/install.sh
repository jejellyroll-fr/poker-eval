#!/usr/bin/env bash
# Install the official precompiled SDL2 framework on a macOS runner.
#
# Homebrew no longer publishes Intel bottles, so `brew install sdl2` compiled
# SDL2 and upgraded its build tools (cmake) from source on every run. The
# upstream disk image holds a universal framework: nothing is compiled here.
#
# Inputs (environment):
#   SDL2_VERSION  release to install, e.g. 2.32.10
#   SDL2_SHA256   expected SHA-256 of the disk image
#   SDL2_PREFIX   destination directory, replaced on each run
#   SDL2_URL      optional override of the official release URL (tests)
set -euo pipefail

fail() {
    echo "setup-sdl2-macos: $*" >&2
    exit 1
}

: "${SDL2_VERSION:?}" "${SDL2_SHA256:?}" "${SDL2_PREFIX:?}"
url="${SDL2_URL:-https://github.com/libsdl-org/SDL/releases/download/release-${SDL2_VERSION}/SDL2-${SDL2_VERSION}.dmg}"

work="$(mktemp -d)"
mounted=""
cleanup() {
    if [ -n "$mounted" ]; then
        hdiutil detach "$work/mnt" -quiet || hdiutil detach "$work/mnt" -force -quiet || true
    fi
    rm -rf "$work"
}
trap cleanup EXIT

dmg="$work/SDL2.dmg"
curl --fail --silent --show-error --location \
    --retry 5 --retry-all-errors --connect-timeout 30 --max-time 300 \
    --output "$dmg" "$url"

actual="$(shasum -a 256 "$dmg" | awk '{print $1}')"
[ "$actual" = "$SDL2_SHA256" ] ||
    fail "SHA-256 mismatch for $url: expected $SDL2_SHA256, got $actual"

mkdir "$work/mnt"
hdiutil attach "$dmg" -readonly -nobrowse -noautoopen -mountpoint "$work/mnt" -quiet
mounted=yes

framework="$work/mnt/SDL2.framework"
[ -d "$framework" ] || fail "SDL2.framework is missing from the disk image"
[ -s "$work/mnt/License.txt" ] || fail "License.txt is missing from the disk image"

version_header="$framework/Headers/SDL_version.h"
component() {
    awk -v name="$1" '$1 == "#define" && $2 == name { print $3 }' "$version_header"
}
found="$(component SDL_MAJOR_VERSION).$(component SDL_MINOR_VERSION).$(component SDL_PATCHLEVEL)"
[ "$found" = "$SDL2_VERSION" ] ||
    fail "version mismatch: expected $SDL2_VERSION, headers say $found"

arch="$(uname -m)"
archs="$(lipo -archs "$framework/SDL2")"
case " $archs " in
    *" $arch "*) ;;
    *) fail "no $arch slice in SDL2.framework (found: $archs)" ;;
esac

rm -rf "$SDL2_PREFIX"
mkdir -p "$SDL2_PREFIX"
# ditto keeps the framework symlinks and the code signature intact.
ditto "$framework" "$SDL2_PREFIX/SDL2.framework"
cp "$work/mnt/License.txt" "$SDL2_PREFIX/License.txt"

echo "SDL2 $found ($archs) installed in $SDL2_PREFIX"
echo "Source: $url"
echo "SHA-256: $actual"
sed -n '1,4p' "$SDL2_PREFIX/License.txt"
# Signing identity, for the record. Integrity is enforced by the pinned digest.
codesign --display --verbose=2 "$SDL2_PREFIX/SDL2.framework" 2>&1 || true

if [ -n "${GITHUB_ENV:-}" ]; then
    # tools/CMakeLists.txt searches CMAKE_PREFIX_PATH, and CMake looks for
    # frameworks in it. PE_SDL2_CI_PREFIX lets the job check what was picked.
    {
        echo "CMAKE_PREFIX_PATH=$SDL2_PREFIX"
        echo "PE_SDL2_CI_PREFIX=$SDL2_PREFIX"
    } >> "$GITHUB_ENV"
fi
