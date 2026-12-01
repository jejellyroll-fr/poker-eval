#!/bin/sh
set -eu

repo_root=$(git rev-parse --show-toplevel)
output_dir=${SEQUENCE_FORM_OUTPUT_DIR:-${TMPDIR:-/tmp}/poker-eval-sequence-form-results}
image_name=poker-eval-sequence-form-oracle:issue344

docker build --platform linux/amd64 \
    -f "$repo_root/research/sequence_form/Dockerfile" \
    -t "$image_name" "$repo_root/research/sequence_form"
mkdir -p "$output_dir"
docker run --rm --platform linux/amd64 --workdir /workspace \
    -v "$repo_root:/workspace:ro" \
    -v "$output_dir:/output" \
    "$image_name" \
    python /workspace/research/sequence_form/run_akq_oracle.py \
        --output /output/akq_sequence_form.json "$@"
