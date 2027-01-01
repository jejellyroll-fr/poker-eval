# Fixed-opponent PLO4 root EV (#555)

## The solver profiles are not equilibria

"Target solver" and "source solver" below name frozen outputs of the production
PLO4 river solver. Neither has converged: NashConv is 11.978816418136029 chips for
the target profile (52-chip initial pot) and 6.318258853713996 chips for the
source profile. The production CFR lane starts from unit reach and ignores the
declared combo weights, while the certificates measure the weighted game. A
native `certified` verdict means the best responses were computed exactly, not
that the profile is close to equilibrium. Deltas against these profiles are not
regret against optimal play.

## Experiment

This bounded river experiment uses source profile `plo4-solver-flush-quads-0`
and target profile `plo4-solver-two-raise-1` on board `KdKsTd8h3d`. The target
tree has 20 decision nodes and 57 total nodes. Each range contains four
weighted combos; 13 private-hand pairs are compatible and their unnormalized
joint weight is `16.75`.

Each fixed-opponent run replaces one target seat while the other seat retains
the target solver's complete frozen strategy. Seat 0 and seat 1 are therefore
separate compositions; values from different seat runs are not one zero-sum
profile and must not be added.

The target ranges are
`AsAhQsQh:1,AcAdJcTh:0.5,KhKc9s9c:2,7c7d5h4c:1` and
`AcAhKcKh:1,QcQdJdJh:2,9h9d7s7h:1,5c5d4h2c:0.5`. The shared target tree hash
is `sha256:b6493f512bb6bee0774ad4304619287f7ca90d21f77e836f64bdb7abf47f5c79`;
range hashes are `sha256:46bdc5b6664e42132aa8e87735338c3d75cfa583e939ba7d96c015c9c54b0193`
and `sha256:7b5e9ef477696360898ab69d7e65204f31d3eeff34abc55b92fc4556aa994791`.

Five candidate profiles are persisted and certified:

1. Target solver reference.
2. Target-fitted mixed-distribution policy.
3. Target-fitted weighted made-category argmax.
4. Source-row made-category argmax under identity node IDs.
5. Source-row made-category argmax under certified decision-signature/seat mapping.

The two category-argmax arms reuse `solver_profile_transfer.build_source_candidate`:
weighted conditional EV aggregation, action scoring and lowest-action tie-break
are shared. The target-fit is an in-sample diagnostic control. It does not
count as held-out generalization evidence.

## Fixed-opponent root EV

Values are candidate EV and signed delta versus target solver reference in
chips. These figures come from separate seat-replacement compositions.

| Target seat | Target solver | Target mixed fit | Target category argmax | Identity source argmax | Certified source argmax |
|---|---:|---:|---:|---:|---:|
| 0 | 42.68616061 | 42.40534229 (`-0.28081832`) | 45.95307911 (`+3.26691850`) | 45.95307911 (`+3.26691850`) | 45.95307911 (`+3.26691850`) |
| 1 | 9.31383939 | 9.78541861 (`+0.47157922`) | 18.02573731 (`+8.71189792`) | 15.91105212 (`+6.59721273`) | 15.91105212 (`+6.59721273`) |

Negative “loss” is possible because a candidate can improve EV against the
specified fixed opponent. Matched category-argmax decomposition is:

| Target seat | Simplification loss: solver − target argmax | Additional transfer loss: target argmax − transfer | Total loss: solver − transfer |
|---|---:|---:|---:|
| 0 | `-3.26691850` | `0.00000000` | `-3.26691850` |
| 1 | `-8.71189792` | `+2.11468519` | `-6.59721273` |

The earlier comparison against the target mixed-distribution fit is a
**cross-family** comparison. Its target-fit-minus-transfer deltas are
`-3.54773682` chips for seat 0 and `-6.12563351` for seat 1. Those are not the
matched category-argmax additional-transfer losses shown above. The difference
separates the candidate-family change from context transfer.

Identity and certified mapping candidates have equal root EV in this fixture.
Their per-combo action distributions differ on one of four combos at target
node 15, but that node has zero compatible joint reach under the one-seat
compositions. PR #700's diagnostic has full coverage (20/20 nodes, 80/80
combos) under both mappings; action-vector comparisons are exact. This
zero-reach finding is specific to the tested policy and ranges.

## Complete-profile best-response quality

These full-profile certificates use both seats' candidate policies. They are
separate from the one-seat fixed-opponent values above.

| Complete profile | Policy EV seat 0 / seat 1 | Best-response EV seat 0 / seat 1 | BR gap seat 0 / seat 1 | NashConv | Exploitability |
|---|---:|---:|---:|---:|---:|
| Target solver | 42.68616061 / 9.31383939 | 45.95307911 / 18.02573731 | 3.26691850 / 8.71189792 | 11.97881642 | 5.98940821 |
| Target mixed fit | 41.77644612 / 10.22355388 | 47.29878498 / 18.92133220 | 5.52233886 / 8.69777832 | 14.22011718 | 7.11005859 |
| Target category argmax | 30.26865672 / 21.73134328 | 52.00000000 / 25.61194030 | 21.73134328 / 3.88059701 | 25.61194030 | 12.80597015 |
| Identity transfer | 30.26865672 / 21.73134328 | 59.76119403 / 25.61194030 | 29.49253731 / 3.88059701 | 33.37313433 | 16.68656716 |
| Certified transfer | 30.26865672 / 21.73134328 | 59.76119403 / 25.61194030 | 29.49253731 / 3.88059701 | 33.37313433 | 16.68656716 |

The target category argmax matches the exact best-response EV against the
frozen target solver for each seat: `45.95307911` and `18.02573731` chips. For
seat 0, it differs from the exact per-combo response at four node/combo pairs
(nodes 6 and 21, combos 1 and 3), all with zero policy-dependent joint reach.
Seat 1 matches at every decision combo. This is a property of this bounded
tree/range fixture, not a general equivalence between category argmax and
best response.

The comparison also shows why fixed-opponent EV and equilibrium robustness
must remain distinct. The target argmax improves against the frozen target
solver in each seat-replacement run, while its full-profile NashConv rises from
`11.97881642` to `25.61194030` chips. The source transfers have still higher
NashConv (`33.37313433`).

## Independent verification and artifacts

The native `pe-plo4-certify` certifier was run on all five complete profiles.
A separate Python oracle enumerates compatible weighted private-hand pairs and
traverses policies from the root without consuming exported conditional action
EV rows. Its best-response routine aggregates compatible opponent hands at an
information set before maximizing, so hero actions cannot condition on the
opponent's hidden combo. Across all five profiles, root and BR values match the
native certifier within `1.5e-14` chips. Showdown hand ranking uses the
repository Omaha evaluator; traversal, information-set aggregation and root
summation are independent of `export_decision_rows()`.

The ten one-seat composition vectors and matched decomposition are in
`results/fixed-opponent-plo4-v1/fixed-opponent-root-ev-plo4-v2.json`.
Complete profile BR/NashConv data are in
`results/fixed-opponent-plo4-v1/five-complete-profile-certificates-v1.json`.
The canonical resolver regeneration is in
`results/solver-complete-policy-transfer-canonical-v2.json`; its v4-profile0 to
v3-profile1 policy hash is
`sha256:c91600ea453419b36c5089f9cf2c59549f0d9f2f0f5957c32ba751c284f02bec`,
with certified NashConv `33.3731343284` chips.
The five-profile tree/policy bundle has an immutable content-hash index in
`results/fixed-opponent-plo4-v1/artifact-e8c72cd1ba8d2086866aacfc-artifact-index.json`.

Rebuild the research tools on a clean worktree:

```sh
cmake --preset release -B build-economic
cmake --build build-economic --target pe-plo4-lane-a pe-plo4-certify pe-strategy-rules -j 8
```

Generate one target-fit category-argmax seat composition (repeat with
`--target-seat 1` for the other seat):

```sh
python3 research/strategy_generalization/fixed_opponent_profile_eval.py   --certify build-economic/tools/pe-plo4-certify   --manifest research/strategy_generalization/results/fixed-opponent-plo4-v1/plo4-solver-two-raise-1-tree-manifest.json   --target-profile research/strategy_generalization/results/fixed-opponent-plo4-v1/plo4-solver-two-raise-1-source-profile.json   --target-fit-argmax-rows research/strategy_generalization/results/solver-profile-rows-plo4-v3.json   --target-fit-argmax-profile-id plo4-solver-two-raise-1   --target-seat 0   --range0 'AsAhQsQh:1,AcAdJcTh:0.5,KhKc9s9c:2,7c7d5h4c:1'   --range1 'AcAhKcKh:1,QcQdJdJh:2,9h9d7s7h:1,5c5d4h2c:0.5'   --max-iterations 64   --output-dir research/strategy_generalization/results/fixed-opponent-plo4-v1   --label target_fit_made_category_argmax-seat0
```

To regenerate the identity or certified transfer candidate from the exported
row reports, use `fixed_opponent_transfer_cli.py`. The reports carry no game
context, so `fixed_opponent_profile_eval.py` rejects them on its own
(`source_game_context_missing`). The wrapper takes the same arguments, reads the
context from the declaring fixture, checks it and calls the evaluator. Board,
range combos, row order and row hashes are checked for both profiles; pot,
stack, invested and big blind are checked for the target against its tree
manifest and are only declared by the fixture for the source.

```sh
python3 research/strategy_generalization/fixed_opponent_transfer_cli.py \
  --certify build-economic/tools/pe-plo4-certify \
  --manifest research/strategy_generalization/results/fixed-opponent-plo4-v1/plo4-solver-two-raise-1-tree-manifest.json \
  --target-profile research/strategy_generalization/results/fixed-opponent-plo4-v1/plo4-solver-two-raise-1-source-profile.json \
  --transfer-source-rows research/strategy_generalization/results/solver-profile-rows-plo4-v4.json \
  --transfer-source-profile-id plo4-solver-flush-quads-0 \
  --transfer-target-rows research/strategy_generalization/results/solver-profile-rows-plo4-v3.json \
  --transfer-target-profile-id plo4-solver-two-raise-1 \
  --mapping-strategy certified-decision-signature \
  --mapping-plan research/strategy_generalization/fixtures/solver-complete-policy-transfer-v1.json \
  --target-seat 0 \
  --range0 'AsAhQsQh:1,AcAdJcTh:0.5,KhKc9s9c:2,7c7d5h4c:1' \
  --range1 'AcAhKcKh:1,QcQdJdJh:2,9h9d7s7h:1,5c5d4h2c:0.5' \
  --output-dir build-economic/fixed-opponent-transfer \
  --label certified_source_row_argmax-seat0
```

The checked-in Python tests recompute all ten one-seat values and all five
complete-profile BR/NashConv values from persisted policies and tree/ranges
without a native binary.

## Erratum

`policy_distribution_match_to_pr700` in the v1 and v2 root reports is wrong. Its
`complete_transfer_hash_note` quotes a `sha256:c91600ea1ed4...` value that no
artifact has, and `complete_transfer_strategy_hash_matches` is `false`. The
matched-fit report from PR #700 records the same strategy hash as the certified
transfer here,
`sha256:c91600ea453419b36c5089f9cf2c59549f0d9f2f0f5957c32ba751c284f02bec`.
Policy, EV and NashConv values are not affected. The report files are left
byte-identical because later frozen protocols pin them.

## Limits

This is one board, range/tree, source-target pair and category-argmax family.
It does not establish population transfer or universal economic loss. Target
fit is in-sample. Deterministic reference baselines and broader source-fit
families are still missing. The certified complete-policy evidence is limited
to this declared mapping and context; no PLO4 turn–river or solver-derived
blocker conclusion follows.
