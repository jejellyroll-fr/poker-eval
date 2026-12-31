#!/bin/sh
set -eu

repo_root=$(git rev-parse --show-toplevel)
output_dir=${SD_CFR_OUTPUT_DIR:-${TMPDIR:-/tmp}/poker-eval-sd-cfr-results}
image_name=poker-eval-deep-cfr-reference:issue343

docker build --platform linux/amd64 \
    -f "$repo_root/research/deep_cfr/Dockerfile" \
    -t "$image_name" "$repo_root/research/deep_cfr"
mkdir -p "$output_dir"
docker run --rm --platform linux/amd64 \
    -v "$repo_root:/workspace:ro" \
    -v "$output_dir:/output" \
    "$image_name" \
    python /workspace/research/sd_cfr/reproduce.py --output /output "$@"
