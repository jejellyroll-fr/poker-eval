#!/bin/bash
# Fail when a .c file directly under tests/ has no CMake entry, or when a
# Python test file has no way to run.
#
# A file with no entry is never compiled by any build and never run by ctest,
# so it silently rots, and tests/ and tests/CMakeLists.txt drift apart.
#
# Every .c file directly under tests/ must be named by a CMakeLists.txt: as
# "<name>.c" in a source list, or as a target name, which is what
# add_poker_test() and add_unity_test() take. The target may live in another
# directory, as the C API tests in bindings/c/CMakeLists.txt do.
#
# Comment lines are removed before the search, so a file named only in a
# comment does not count as registered.
#
# Python test files have their own rules (found by name, run or registered or
# listed with a reason), checked by scripts/ci/python_tests.py, called last.
#
# The other half of the problem, an entry that never becomes a target, is a
# configure-time error in tests/CMakeLists.txt, so it needs neither a build
# tree nor this script.
#
# Usage: scripts/check_test_registration.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
SOURCE_DIR="$(dirname "$SCRIPT_DIR")"
TESTS_DIR="$SOURCE_DIR/tests"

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
trap 'rm -f "$entries"' EXIT
# Word splitting is wanted: find prints one path per line.
# shellcheck disable=SC2086
for file in $cmake_files; do
    sed 's/#.*//' "$file" >> "$entries"
done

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
    exit 1
fi

echo "ok: all $total .c files in tests/ have a CMake entry"

python3 "$SCRIPT_DIR/ci/python_tests.py" check
