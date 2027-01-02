#!/usr/bin/env bash
set -eu
here=$(cd "$(dirname "$0")" && pwd)
cd "${1:?Supply the poker-eval checkout}"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cc -O1 -Wl,--gc-sections -ffunction-sections -fdata-sections -Iinclude "$here/check-width.c" \
 src/range/{pe_range,AdvancedRangeParser,StudRangeParser}.c \
 src/core/{t_nbits,t_topcard,t_straight,t_cardmasks,t_topfivecards,deck_std,deck,cardmask_compat}.c \
 src/distributions/{omaha_distributions,plo_nomenclature,plo_integration,hand_distribution,holdem_distributions}.c \
 src/equity/{omaha_preflop,pineapple_preflop}.c -lm -o "$tmp/width"
"$tmp/width"
