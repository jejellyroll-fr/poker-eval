#!/bin/sh
set -eu

repo_root=$(git rev-parse --show-toplevel)
output_dir=${FICTITIOUS_PLAY_OUTPUT_DIR:-${TMPDIR:-/tmp}/poker-eval-fictitious-play-results}
image_name=poker-eval-fictitious-play-reference:issue353

docker build --platform linux/amd64 \
    -f "$repo_root/research/fictitious_play/Dockerfile" \
    -t "$image_name" "$repo_root/research/fictitious_play"
mkdir -p "$output_dir"
docker run --rm --platform linux/amd64 \
    -v "$repo_root:/workspace:ro" \
    -v "$output_dir:/output" \
    "$image_name" \
    python /workspace/research/fictitious_play/run.py \
        --output /output/report.json "$@"
