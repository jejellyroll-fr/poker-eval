#!/usr/bin/env bash
set -eu
source_dir=$(cd "${1:?Indiquer le répertoire du dépôt poker-eval}" && pwd)
cd "$(dirname "$0")"
echo "Révision poker-eval utilisée"
git -C "$source_dir" rev-parse HEAD
cc -O3 -I"$source_dir/include" native.c "$source_dir"/src/core/{t_nbits,t_topcard,t_topfivecards,t_straight,t_cardmasks,t_botfivecards}.c -o native
node verifier.cjs --native
