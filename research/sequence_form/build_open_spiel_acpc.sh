#!/bin/sh
set -eu

if [ "$#" -ne 1 ]; then
    echo "Usage: sh build_open_spiel_acpc.sh NEW_BUILD_DIRECTORY" >&2
    exit 2
fi
if [ -e "$1" ]; then
    echo "Build directory must not already exist: $1" >&2
    exit 2
fi
mkdir -p "$1"
root=$(cd "$1" && pwd)
python_executable=${PYTHON_EXECUTABLE:-$(command -v python3)}
archive="$root/open_spiel-1.2.tar.gz"
curl -fsSL https://files.pythonhosted.org/packages/15/fa/b850c0b6c67643e12839deaa65a9775fcdd88eab747e0311e1a13aee0a89/open_spiel-1.2.tar.gz -o "$archive"
"$python_executable" - "$archive" <<'PY'
import hashlib
import sys
from pathlib import Path

expected = "e2ed97c603c1bc1db4bed1986440ff4f78ea742953c36aa586cf53e85d06a734"
if hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest() != expected:
    raise SystemExit("OpenSpiel source checksum mismatch")
PY
tar -xzf "$archive" -C "$root"
mkdir "$root/python"
OPEN_SPIEL_BUILD_WITH_ACPC=ON cmake -S "$root/open_spiel-1.2/open_spiel" -B "$root/build" \
    -DPython3_EXECUTABLE="$python_executable" -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_LIBRARY_OUTPUT_DIRECTORY="$root/python"
OPEN_SPIEL_BUILD_WITH_ACPC=ON cmake --build "$root/build" --target pyspiel --parallel "${BUILD_JOBS:-4}"
echo "Use PYTHONPATH=$root/python to load the ACPC-enabled pyspiel module."
