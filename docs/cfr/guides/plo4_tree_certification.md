# PLO4 multi-size tree: frozen strategy certification (issue #632)

Issue #632 adds exact certification of a frozen per-combo strategy on the
versioned multi-size PLO4 river tree from issue #629. The code is in
`include/poker_eval/solver/pe_plo4_tree_profile.h`,
`src/solver/domain/plo4_tree_profile.c`, `tools/pe_plo4_lane_a.c` and
`tools/pe_plo4_certify.c`. Nothing in this path samples.

## Frozen profile

`pe-plo4-lane-a --frozen-strategy PATH` captures the solver's average policy
for the declared tree and weighted ranges and writes a
`pe-plo4-frozen-strategy/v1` JSON file. It requires `--bet-fractions` and
both explicit ranges (`--range0`, `--range1`).

A profile links to one exact game through four SHA-256 fields:

- `tree_hash`: canonical hash of the versioned tree, including its config,
  node states, actions and child links;
- `range_hashes`: canonical weighted-range hashes for both seats, including
  zero-weight combos;
- `board`: the five-card board;
- `strategy_hash`: SHA-256 of the canonical profile serialization.

The header also records `schema`, `game`, `combo_width`, `averaging`
(`average_policy`) and `quantization` (`float64`). For every decision node,
in the tree's deterministic preorder, `decisions[]` holds:

| Field | Meaning |
|---|---|
| `node` | decision node ID in the declared tree |
| `path` | canonical root-to-node action path |
| `player` | acting seat, 0 or 1 |
| `action_ids` | action IDs in the exact order of the tree node |
| `probabilities` | one row per action, each an array over the padded combo width |

`probabilities[a][c]` is the probability of action `a` for combo `c`.
Zero-weight combos and padding slots are included in the width and are
normalized like all other rows. Each row must be finite, in `[0, 1]` and sum
to `1.0` within the validation tolerance.

## Validation and rejection

`pe_plo4_tree_profile_validate` requires the profile to match the tree,
ranges and board: tree hash, both range hashes, board equality, combo width,
decision count, exact preorder node order, node ID, path, player, action
count, every action ID in order, and valid normalized probabilities.
`pe_plo4_cert_evaluate_tree_profile` and the solve entry points reject any
mismatch with `PE_SOLVER_ERR_INVALID_CONFIG`.

The CLI also rejects any mismatch between the manifest and its declared
game: it rebuilds the tree from the manifest config and checks the tree hash,
decision/terminal counts, max action count, every node's state, actions and
terminal payoffs, both range hashes, and the profile header before measuring.
In the C test, mutations cover changed range weight, extra or removed raise
sizes, changed pot, mismatched action order and a non-normalized row. The CLI
script additionally covers manifest tree/range hash, pot, omitted raises,
terminal payoff, action order, probability normalization, a missing decision
row, an off-tree node, an incompatible profile tree hash and a changed
strategy hash.

## Exact measure and normalization

The certifier evaluates the frozen profile with the independent exact
best-response solver over the complete declared tree and all legal ordered
deal pairs under the declared range prior.

- Terminal values are in chips, net of each player's own investment.
  Showdowns use the declared pot and legal deals; folds use the manifest
  payoffs.
- Values are weighted by the declared joint range prior over legal disjoint
  combos; `combo_width` includes zero-weight combos and padding slots.
- `policy_value[p]` is the EV of the frozen strategy for seat `p`.
- `br_value[p]` is the best response for seat `p` against the fixed
  opponent strategy.
- `br_gap[p] = br_value[p] - policy_value[p]`, clamped at zero against
  round-off.
- `nashconv = br_gap[0] + br_gap[1]`; for two-player zero-sum games
  `exploitability = nashconv / 2`. Percentages divide by the declared root
  pot.

`verdict: certified` requires both best responses to converge over the whole
declared tree, including rows with zero reach probability. The report
reports the certification cost as `br_iterations`, decision nodes, terminal
nodes and combo width. For the published example the tree has 24 decision
nodes, 45 terminals, width 4 and takes 3 and 4 best-response iterations.

`tests/test_plo4_tree_certification.c` checks the measure against an
independent exhaustive pure-response oracle on a tiny multi-size tree with
re-raises, short all-in, folds and blocking. The oracle enumerates every
hero pure strategy, not a best-response fixed point. It also checks legacy
single-size certification parity.

## Scope

This certifies only the declared heads-up PLO4 river game: the frozen tree
in the manifest, the declared weighted ranges and board, the declared rake
and rules, exact tree enumeration and exact best responses. It does not
certify other streets, other trees, sampled ranges, or a solver's public
claim beyond those inputs.

This profile format is a versioned interchange prepared for issue #347. It
does not implement Monker or external CSV import, external EV provenance,
or speculative strategy synthesis.

## Running the published example

The committed artefacts are:

- `docs/cfr/research/plo4_river_multi_size_manifest.json` (issue #629 tree);
- `docs/cfr/research/plo4_river_frozen_strategy.json` (64-iteration average
  policy captured from lane A);
- `docs/cfr/research/plo4_river_tree_certificate.json` (certified report).

Reproduce them from the repository root:

```bash
R0="AsAhKdQd:2,AsKhQcJc:0.5,QcQdJcJd:0,KcKd7h6h:1.5"
R1="AhAcQdJd:1,KhQhJhTh:2,AcAd7c6c:1,9s9h8s7s:1"

./build/tools/pe-plo4-lane-a \
  --pot 20 --stack 80 --invested 0 --big-blind 2 \
  --bet-fractions 0.5,1 --min-raise 2 --combos 8 \
  --iterations 64 --exploitability-interval 64 \
  --range0 "$R0" --range1 "$R1" \
  --frozen-strategy docs/cfr/research/plo4_river_frozen_strategy.json

./build/tools/pe-plo4-certify \
  --tree-manifest docs/cfr/research/plo4_river_multi_size_manifest.json \
  --frozen-strategy docs/cfr/research/plo4_river_frozen_strategy.json \
  --range0 "$R0" --range1 "$R1" \
  --max-iterations 64 \
  > docs/cfr/research/plo4_river_tree_certificate.json
```

The result is `verdict: certified` with NashConv `6.1605033860888199` and
exploitability `3.0802516930444099` chips per hand. These equal the lane A
solve metrics for the same 64-iteration solve.

## Checks

- `tests/test_plo4_tree_certification.c` — exhaustive oracle, profile
  validation mutations and legacy parity.
- `benchmarks/solver/check_plo4_tree_certification.py` — CLI round trip,
  manifest/profile mutation rejection, published profile and report
  reproducibility. Registered as CTest `pe_plo4_tree_certification_cli`.
- Existing `test_plo4_certification`, `test_plo4_river_tree` and
  `plo4_certify_docs_example.py` cover the legacy path and tree layer.
