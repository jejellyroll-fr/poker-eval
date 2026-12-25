#!/usr/bin/env bash
# Start the SDL2 GUI on the dummy video driver, require it to stay up, then ask
# it to quit. SDL turns SIGTERM into SDL_QUIT, so a healthy GUI exits with 0.
# `--help` returns before SDL_Init and cannot show any of this.
#
# usage: gui_launch_smoke.sh BINARY
#
# PE_SMOKE_REQUIRE_LIBRARY (macOS): a library the process must have loaded, for
# one that is opened at run time, as sdl2-compat does with SDL3.
set -euo pipefail

binary="${1:?usage: gui_launch_smoke.sh BINARY}"
[ -x "$binary" ] || { echo "not an executable: $binary" >&2; exit 2; }
binary="$(cd "$(dirname "$binary")" && pwd)/$(basename "$binary")"

required="${PE_SMOKE_REQUIRE_LIBRARY:-}"
if [ -n "$required" ]; then
    [ -f "$required" ] || { echo "no such library: $required" >&2; exit 2; }
    required="$(cd "$(dirname "$required")" && pwd -P)/$(basename "$required")"
fi

# The GUI saves a session file in its working directory.
cd "${RUNNER_TEMP:-$(mktemp -d)}"

export SDL_VIDEODRIVER=dummy
export SDL_RENDER_DRIVER=software
if [ -n "$required" ]; then
    # dyld lists every image it loads, including those opened with dlopen.
    log="$(mktemp)"
    DYLD_PRINT_LIBRARIES=1 SDL2COMPAT_DEBUG_LOGGING=1 "$binary" 2>"$log" &
else
    "$binary" &
fi
pid=$!
sleep "${PE_SMOKE_STARTUP_SECONDS:-5}"
# Everything else on stderr, the dyld listing left aside.
show_log() {
    [ -z "$required" ] || grep -v '^dyld' "$log" >&2 || true
}
if ! kill -0 "$pid" 2>/dev/null; then
    status=0
    wait "$pid" || status=$?
    show_log
    echo "GUI exited during startup with status $status"
    exit 1
fi
kill -TERM "$pid"
for _ in $(seq 1 "${PE_SMOKE_QUIT_SECONDS:-30}"); do
    kill -0 "$pid" 2>/dev/null || break
    sleep 1
done
if kill -0 "$pid" 2>/dev/null; then
    kill -KILL "$pid"
    echo "GUI did not quit after SIGTERM"
    exit 1
fi
status=0
wait "$pid" || status=$?
show_log
[ "$status" -eq 0 ] || exit "$status"
if [ -n "$required" ]; then
    if ! grep -F -- "$required" "$log"; then
        echo "GUI never loaded $required; SDL libraries it did load:"
        grep -i 'sdl' "$log" || true
        exit 1
    fi
fi
echo "GUI started, ran its event loop and quit cleanly"
