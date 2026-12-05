# Strategy generalization research protocol

This package starts the reproducible split-manifest layer for issue #555. It
is an offline research adapter and does not add a solver dependency or change
runtime behavior.

## Grouped split manifest

`splits.py` reads `pe-strategy-generalization-campaign/v1` JSON. Every case
records hashes for its exact game context and exported rows, plus stable IDs
for its solver tree family, board/suit-isomorphism class, range family, and
trajectory. Cases sharing any one of these protected identifiers are joined
into one connected group. This prevents duplicate contexts, suit-isomorphic
boards, sibling trees/ranges, or checkpoints from the same trajectory crossing
a split. An exact context hash cannot be assigned to two different board
isomorphism classes.

The campaign seed deterministically assigns whole groups to training,
validation, and a final test partition. The report includes all source hashes,
group IDs, split membership, and explicit false claims for any strategy
evaluation or model-supplied numerical result. The script does not read or
modify source exports.

```sh
python research/strategy_generalization/splits.py \
  campaign.json --output split-report.json
```

Each case has this shape:

```json
{
  "case_id": "plo4-river-board-family-01",
  "game_context_sha256": "<64 lowercase hex characters>",
  "rows_sha256": "<64 lowercase hex characters>",
  "tree_family": "river-tree-v1",
  "board_isomorphism_class": "board-class-01",
  "range_family": "weighted-range-01",
  "trajectory_id": "solver-seed-01"
}
```

The campaign requires at least three independent connected groups. This
minimum ensures train, validation, and test are each non-empty. A shared
identifier joins cases transitively, so a group that becomes too large fails
instead of silently leaking across partitions.

## Scope and trust boundary

This split tool provides provenance and leakage controls only. It does not
claim out-of-domain poker performance, compute EV/regret, learn the integer
scorecard, parse model proposals, or certify a complete strategy. Those results
must be recomputed by the deterministic solver evaluator for the exact game
and action mapping. Incompatible contexts remain unsupported. The report must
not treat candidate-supplied certificates or numerical claims as evidence.

The next layer must bind supported held-out fixtures to the existing
scorecard/rule evaluators and the bounded same-game best-response adapter,
then publish measured in-domain/OOD results and an explicit LLM GO/NO-GO. This
manifest tool alone does not satisfy the remaining acceptance criteria.
