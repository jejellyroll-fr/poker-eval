#!/bin/sh
set -eu

repo_root=$(git rev-parse --show-toplevel)
output_dir=${STRATEGY_INTEROP_OUTPUT_DIR:-${TMPDIR:-/tmp}/poker-eval-strategy-certificates}
image_name=poker-eval-sequence-form-oracle:issue344

docker build --platform linux/amd64 \
    -f "$repo_root/research/sequence_form/Dockerfile" \
    -t "$image_name" "$repo_root/research/sequence_form"
mkdir -p "$output_dir"
docker run --rm --platform linux/amd64 \
    -v "$repo_root:/workspace:ro" \
    -v "$output_dir:/output" \
    "$image_name" \
    python /workspace/research/strategy_interop/certify.py "$@"
