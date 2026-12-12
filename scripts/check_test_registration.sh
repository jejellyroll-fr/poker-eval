#!/bin/bash
# Keep tests/ and its CMake wiring in step.
#
# Phase 1, always: every .c file directly under tests/ must be named by a
# CMakeLists.txt, either as "<name>.c" in a source list or as a target name.
# A file named nowhere is never compiled and never run, so it silently rots.
# Comment lines are removed first, so a name that only appears in a comment
# does not count as registered.
#
# Phase 2, with --build: every source listed in TEST_SOURCES must become a
# target in that configured build tree. That list feeds add_poker_test(), which
# can return before add_executable(), and that is how enumtest1..7 lost their
# target when OpenMP was off. A test the configure step left out on purpose is
# written by tests/CMakeLists.txt to skipped-tests.txt in the build tree, and
# only a name in that file may go without a target. A stale entry, whose file
# no longer exists, fails either way.
#
# BENCHMARK_TESTS is left out on purpose: nothing reads it, and the one
# benchmark that is built has its own add_executable().
#
# Usage:
#   scripts/check_test_registration.sh [--source DIR] [--build DIR]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

SOURCE_DIR="$PROJECT_ROOT"
BUILD_DIR=""

while [ $# -gt 0 ]; do
    case "$1" in
        --source) SOURCE_DIR="${2:?--source needs a directory}"; shift 2 ;;
        --build)  BUILD_DIR="${2:?--build needs a directory}";  shift 2 ;;
        -h|--help) sed -n '2,22p' "${BASH_SOURCE[0]}"; exit 0 ;;
        *) echo "error: unknown argument: $1" >&2; exit 2 ;;
    esac
done

TESTS_DIR="$SOURCE_DIR/tests"
TESTS_CMAKELISTS="$TESTS_DIR/CMakeLists.txt"

if [ ! -d "$TESTS_DIR" ]; then
    echo "error: no tests directory at $TESTS_DIR" >&2
    exit 2
fi

cmake_files=$(find "$SOURCE_DIR" -name CMakeLists.txt -type f \
    -not -path "*/tests/unity/*" -not -path "*/build*/*")
if [ -z "$cmake_files" ]; then
    echo "error: no CMakeLists.txt under $SOURCE_DIR" >&2
    exit 2
fi

# One copy of every CMake entry, with comments removed.
entries=$(mktemp)
sources=$(mktemp)
depends=$(mktemp)
trap 'rm -f "$entries" "$sources" "$depends"' EXIT

# Word splitting is wanted for the two find results below.
# shellcheck disable=SC2086
for file in $cmake_files; do
    sed 's/#.*//' "$file" >> "$entries"
done

failed=0

# --- Phase 1: every .c under tests/ has an entry -------------------------
total=0
missing=0
for src in "$TESTS_DIR"/*.c; do
    [ -e "$src" ] || continue
    total=$((total + 1))
    name="$(basename "$src" .c)"
    if ! grep -qwF "$name" "$entries"; then
        echo "no CMake entry names ${src#"$SOURCE_DIR"/}"
        missing=$((missing + 1))
    fi
done

if [ "$missing" -ne 0 ]; then
    echo ""
    echo "$missing of $total .c files in tests/ have no CMake entry."
    echo "Give each one a target, or delete it."
    failed=1
else
    echo "ok: all $total .c files in tests/ have a CMake entry"
fi

# --- Phase 2: every listed source becomes a target -----------------------
if [ -n "$BUILD_DIR" ]; then
    if [ ! -f "$BUILD_DIR/CMakeCache.txt" ]; then
        echo "error: $BUILD_DIR is not a configured build tree" >&2
        exit 2
    fi

    if [ ! -f "$TESTS_CMAKELISTS" ]; then
        echo "error: no $TESTS_CMAKELISTS" >&2
        exit 2
    fi

    # CMake records sources with the path it was configured from, which can
    # differ from this script's view (/tmp is a link on macOS).
    cache_source="$(sed -n 's/^CMAKE_HOME_DIRECTORY:INTERNAL=//p' "$BUILD_DIR/CMakeCache.txt" | head -1)"
    build_tests_dir="${cache_source:-$SOURCE_DIR}/tests"

    depend_files=$(find "$BUILD_DIR" -name DependInfo.cmake -type f)
    if [ -z "$depend_files" ]; then
        echo "error: no DependInfo.cmake under $BUILD_DIR" >&2
        echo "configure that tree with -DBUILD_TESTS=ON" >&2
        exit 2
    fi
    # shellcheck disable=SC2086
    cat $depend_files > "$depends"

    # Written by tests/CMakeLists.txt for the tests it leaves out on purpose.
    skipped_file="$BUILD_DIR/tests/skipped-tests.txt"

    # The list that feeds add_poker_test().
    awk '/^set\(TEST_SOURCES/{inside=1;next}
         inside && /^\)/{inside=0;next}
         inside{sub(/#.*/,""); gsub(/[ \t]/,"");
                if ($0 != "") print $0}' "$TESTS_CMAKELISTS" > "$sources"

    listed=0
    unbuilt=0
    skipped=0
    while IFS= read -r entry_name; do
        [ -n "$entry_name" ] || continue
        listed=$((listed + 1))
        name="${entry_name%.c}"
        src="$build_tests_dir/$entry_name"
        grep -qF "$src" "$depends" && continue
        if [ ! -e "$src" ]; then
            echo "listed in TEST_SOURCES but not on disk: ${src#"$SOURCE_DIR"/}"
            unbuilt=$((unbuilt + 1))
            continue
        fi
        if [ -f "$skipped_file" ] && grep -qxF "$name" "$skipped_file"; then
            skipped=$((skipped + 1))
            continue
        fi
        echo "listed in TEST_SOURCES but no target in $BUILD_DIR: ${src#"$SOURCE_DIR"/}"
        unbuilt=$((unbuilt + 1))
    done < "$sources"

    if [ "$unbuilt" -ne 0 ]; then
        echo ""
        echo "$unbuilt of $listed listed sources never became a target."
        echo "Check why add_poker_test() returned before add_executable()."
        failed=1
    else
        echo "ok: all $listed listed sources have a target in $BUILD_DIR" \
             "($skipped skipped on purpose, see $skipped_file)"
    fi
fi

exit "$failed"
