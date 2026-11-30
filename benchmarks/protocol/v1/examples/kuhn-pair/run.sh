#!/bin/sh
set -eu

repo_root=$(git rev-parse --show-toplevel)
cpu_model=${PE_BENCH_CPU_MODEL:?Set PE_BENCH_CPU_MODEL to the exact host CPU model}
output_dir=${PE_BENCH_OUTPUT_DIR:-${TMPDIR:-/tmp}/poker-eval-kuhn-benchmark}
source_commit=$(git -C "$repo_root" rev-parse HEAD)
image_name=poker-eval-sequence-form-benchmark:protocol-v1

docker build --platform linux/amd64 \
    -f "$repo_root/research/sequence_form/Dockerfile" \
    -t "$image_name" "$repo_root/research/sequence_form"
mkdir -p "$output_dir"
for algorithm in sequence-lp egt; do
    docker run --rm --platform linux/amd64 \
        -v "$repo_root:/workspace:ro" \
        -v "$output_dir:/output" \
        "$image_name" \
        python /workspace/benchmarks/protocol/v1/run.py \
            "/workspace/benchmarks/protocol/v1/examples/kuhn-pair/$algorithm.json" \
            --run-dir "/output/$algorithm" \
            --output "/output/$algorithm/benchmark.json" \
            --cpu-model "$cpu_model" \
            --source-commit "$source_commit"
done
docker run --rm --platform linux/amd64 \
    -v "$repo_root:/workspace:ro" \
    -v "$output_dir:/output" \
    "$image_name" \
    python /workspace/benchmarks/protocol/v1/validate.py compare \
        /output/sequence-lp/benchmark.json /output/egt/benchmark.json \
        --left-manifest /workspace/benchmarks/protocol/v1/examples/kuhn-track-a.json \
        --right-manifest /workspace/benchmarks/protocol/v1/examples/kuhn-track-a.json
