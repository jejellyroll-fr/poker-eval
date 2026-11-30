#!/bin/sh
set -eu

repo_root=$(git rev-parse --show-toplevel)
reference_revision=0e4de9b3015640b3abceb431a9ff45cb18bbcd75
model_sha256=bf365b6f0be9d249b026f12778faab1f2114c9d6d6702e9c4bbf983f1636f93f
reference_dir=${DDCFR_REFERENCE_DIR:-${TMPDIR:-/tmp}/poker-eval-ddcfr-${reference_revision}}
output_dir=${DDCFR_OUTPUT_DIR:-${TMPDIR:-/tmp}/poker-eval-ddcfr-results}
image_name=poker-eval-ddcfr-reference:issue342

if [ ! -d "$reference_dir/.git" ]; then
    if [ -e "$reference_dir" ]; then
        echo "reference path exists but is not a Git checkout: $reference_dir" >&2
        exit 1
    fi
    git clone https://github.com/rpSebastian/DDCFR.git "$reference_dir"
fi
git -C "$reference_dir" checkout --detach "$reference_revision"
actual_revision=$(git -C "$reference_dir" rev-parse HEAD)
if [ "$actual_revision" != "$reference_revision" ]; then
    echo "unexpected DDCFR revision: $actual_revision" >&2
    exit 1
fi
dirty_sources=$(git -C "$reference_dir" status --short --untracked-files=all -- \
    ddcfr scripts models results nfg)
if [ -n "$dirty_sources" ] || \
    ! git -C "$reference_dir" diff --quiet "$reference_revision" -- \
        ddcfr scripts models results nfg; then
    echo "pinned DDCFR source, model, baseline, or game data contains local changes" >&2
    exit 1
fi
if command -v sha256sum >/dev/null 2>&1; then
    printf '%s  %s\n' "$model_sha256" "$reference_dir/models/model.pkl" | sha256sum -c -
else
    printf '%s  %s\n' "$model_sha256" "$reference_dir/models/model.pkl" | shasum -a 256 -c -
fi

docker build --platform linux/amd64 \
    -f "$repo_root/research/ddcfr/Dockerfile" \
    -t "$image_name" "$repo_root/research/ddcfr"
mkdir -p "$output_dir"
docker run --rm --platform linux/amd64 \
    -v "$repo_root:/workspace:ro" \
    -v "$reference_dir:/ddcfr:ro" \
    -v "$output_dir:/output" \
    "$image_name" \
    python /workspace/research/ddcfr/reproduce.py \
        --reference /ddcfr --output /output \
        --reference-revision "$reference_revision" "$@"
