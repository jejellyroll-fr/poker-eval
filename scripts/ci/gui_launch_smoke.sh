#!/usr/bin/env bash
# Start the SDL2 GUI on the dummy video driver, require it to stay up, then ask
# it to quit. SDL turns SIGTERM into SDL_QUIT, so a healthy GUI exits with 0.
# `--help` returns before SDL_Init and cannot show any of this.
#
# usage: gui_launch_smoke.sh BINARY
set -euo pipefail

binary="${1:?usage: gui_launch_smoke.sh BINARY}"
[ -x "$binary" ] || { echo "not an executable: $binary" >&2; exit 2; }
binary="$(cd "$(dirname "$binary")" && pwd)/$(basename "$binary")"

# The GUI saves a session file in its working directory.
cd "${RUNNER_TEMP:-$(mktemp -d)}"

export SDL_VIDEODRIVER=dummy
export SDL_RENDER_DRIVER=software
"$binary" &
pid=$!
sleep "${PE_SMOKE_STARTUP_SECONDS:-5}"
if ! kill -0 "$pid" 2>/dev/null; then
    status=0
    wait "$pid" || status=$?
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
wait "$pid"
echo "GUI started, ran its event loop and quit cleanly"
