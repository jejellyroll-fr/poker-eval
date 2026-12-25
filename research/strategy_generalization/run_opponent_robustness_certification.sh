#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo_root"

profile_dir="${1:-research/strategy_generalization/results/opponent-robustness-v1/combined-profiles}"
default_certificate_dir="research/strategy_generalization/results/opponent-robustness-v1/native-certificates"
certificate_dir="${2:-$default_certificate_dir}"
manifest="research/strategy_generalization/results/fixed-opponent-plo4-v1/plo4-solver-two-raise-1-tree-manifest.json"
mkdir -p "$certificate_dir"

count=0
for profile in "$profile_dir"/*.json; do
    [[ -f "$profile" ]] || { echo "No combined profile documents in $profile_dir" >&2; exit 1; }
    name="$(basename "$profile" .json)"
    ./build-economic/tools/pe-plo4-certify \
        --tree-manifest "$manifest" \
        --frozen-strategy "$profile" \
        --range0 'AsAhQsQh:1,AcAdJcTh:0.5,KhKc9s9c:2,7c7d5h4c:1' \
        --range1 'AcAhKcKh:1,QcQdJdJh:2,9h9d7s7h:1,5c5d4h2c:0.5' \
        --max-iterations 64 > "$certificate_dir/$name.json"
    count=$((count + 1))
done

[[ "$count" -eq 24 ]] || { echo "Expected 24 profiles, certified $count" >&2; exit 1; }
echo "Wrote $count native certificates to $certificate_dir"

# The report embeds the certificates of the default directory only, so a run
# into another directory verifies its own output and leaves the report alone.
if [[ "$certificate_dir" -ef "$default_certificate_dir" ]]; then
    python3 research/strategy_generalization/opponent_robustness.py \
        --output research/strategy_generalization/results/opponent-robustness-v1.json
fi
python3 research/strategy_generalization/verify_opponent_robustness_certificates.py "$certificate_dir"
