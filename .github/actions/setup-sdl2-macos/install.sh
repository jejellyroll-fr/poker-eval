#!/usr/bin/env bash
# Install an official precompiled SDL2 framework on a macOS runner: SDL2
# itself, or sdl2-compat, whose image embeds the SDL3 framework it loads.
#
# Homebrew no longer publishes Intel bottles, so `brew install sdl2` compiled
# SDL2 and upgraded its build tools (cmake) from source on every run. The
# upstream disk image holds a universal framework: nothing is compiled here.
#
# Inputs (environment):
#   SDL2_FLAVOR   sdl2 (default) or sdl2-compat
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
flavor="${SDL2_FLAVOR:-sdl2}"
case "$flavor" in
    sdl2)
        asset="SDL/releases/download/release-${SDL2_VERSION}/SDL2-${SDL2_VERSION}.dmg"
        licence_name="License.txt"
        ;;
    sdl2-compat)
        asset="sdl2-compat/releases/download/release-${SDL2_VERSION}/sdl2-compat-${SDL2_VERSION}.dmg"
        licence_name="LICENSE.txt"
        ;;
    *) fail "unknown SDL2_FLAVOR: $flavor" ;;
esac
url="${SDL2_URL:-https://github.com/libsdl-org/$asset}"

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
[ -s "$work/mnt/$licence_name" ] || fail "$licence_name is missing from the disk image"

version_header="$framework/Headers/SDL_version.h"
component() {
    awk -v name="$1" '$1 == "#define" && $2 == name { print $3 }' "$version_header"
}
found="$(component SDL_MAJOR_VERSION).$(component SDL_MINOR_VERSION).$(component SDL_PATCHLEVEL)"
[ "$found" = "$SDL2_VERSION" ] ||
    fail "version mismatch: expected $SDL2_VERSION, headers say $found"

arch="$(uname -m)"
require_slice() {
    archs="$(lipo -archs "$1")"
    case " $archs " in
        *" $arch "*) ;;
        *) fail "no $arch slice in $2 (found: $archs)" ;;
    esac
}
if [ "$flavor" = sdl2-compat ]; then
    sdl3="$framework/Versions/A/Frameworks/SDL3.framework/Versions/A/SDL3"
    [ -f "$sdl3" ] || fail "the embedded SDL3.framework is missing"
    require_slice "$sdl3" SDL3.framework
fi
require_slice "$framework/SDL2" SDL2.framework

rm -rf "$SDL2_PREFIX"
mkdir -p "$SDL2_PREFIX"
# ditto keeps the framework symlinks and the code signature intact.
ditto "$framework" "$SDL2_PREFIX/SDL2.framework"
cp "$work/mnt/$licence_name" "$SDL2_PREFIX/$licence_name"

echo "$flavor $found ($archs) installed in $SDL2_PREFIX"
echo "Source: $url"
echo "SHA-256: $actual"
sed -n '1,4p' "$SDL2_PREFIX/$licence_name"
# Signing identity, for the record. Integrity is enforced by the pinned digest.
codesign --display --verbose=2 "$SDL2_PREFIX/SDL2.framework" 2>&1 || true

if [ -n "${GITHUB_ENV:-}" ]; then
    if [ "$flavor" = sdl2 ]; then
        # tools/CMakeLists.txt searches CMAKE_PREFIX_PATH, and CMake looks for
        # frameworks in it. PE_SDL2_CI_PREFIX lets the job check what was
        # picked.
        {
            echo "CMAKE_PREFIX_PATH=$SDL2_PREFIX"
            echo "PE_SDL2_CI_PREFIX=$SDL2_PREFIX"
        } >> "$GITHUB_ENV"
    else
        # A second SDL2 beside the first: the step that wants it says so.
        echo "PE_SDL2_COMPAT_PREFIX=$SDL2_PREFIX" >> "$GITHUB_ENV"
    fi
fi
