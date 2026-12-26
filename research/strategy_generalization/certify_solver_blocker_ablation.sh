#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$repo_root"
certify="${PE_PLO4_CERTIFY:-$repo_root/build-native/tools/pe-plo4-certify}"
result_dir="research/strategy_generalization/results/fixed-opponent-plo4-v1"
profile_dir="$result_dir/native-blocker-profiles"
manifest="$result_dir/plo4-solver-two-raise-1-tree-manifest.json"
range0='AsAhQsQh:1,AcAdJcTh:0.5,KhKc9s9c:2,7c7d5h4c:1'
range1='AcAhKcKh:1,QcQdJdJh:2,9h9d7s7h:1,5c5d4h2c:0.5'
python_bin="${PYTHON:-python3}"

"$python_bin" research/strategy_generalization/export_native_blocker_profiles.py
[ -x "$certify" ] || { echo "native certifier is not executable: $certify" >&2; exit 1; }

for seat in 0 1; do
    for arm in A B C D; do
        strategy="$profile_dir/blocker-${arm}-hero-${seat}.json"
        output="$result_dir/native-blocker-${arm}-hero-${seat}.json"
        staged="$(mktemp "$result_dir/.native-blocker-${arm}-hero-${seat}.XXXXXX")"
        trap 'if [ -n "${staged:-}" ]; then rm -f "$staged"; fi' EXIT
        "$certify" --tree-manifest "$manifest" --frozen-strategy "$strategy" \
            --range0 "$range0" --range1 "$range1" --max-iterations 512 \
            > "$staged"
        "$python_bin" -c 'import json, sys; value = json.load(open(sys.argv[1], encoding="utf-8")); assert isinstance(value, dict)' "$staged"
        mv -f "$staged" "$output"
        staged=""
        trap - EXIT
    done
done
