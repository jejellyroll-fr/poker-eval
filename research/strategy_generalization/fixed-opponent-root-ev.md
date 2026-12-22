# Fixed-opponent PLO4 root EV (#555)

## Experiment

This bounded river experiment uses source profile `plo4-solver-flush-quads-0`
and target profile `plo4-solver-two-raise-1` (board `KdKsTd8h3d`). Each
candidate policy replaces one target seat while the other seat retains the
target solver's complete frozen strategy. Seat 0 and seat 1 are evaluated in
separate compositions, so the two seat values in different arms do not form a
single zero-sum profile and must not be added across arms.

The target ranges are `AsAhQsQh:1,AcAdJcTh:0.5,KhKc9s9c:2,7c7d5h4c:1` and
`AcAhKcKh:1,QcQdJdJh:2,9h9d7s7h:1,5c5d4h2c:0.5`. The shared target tree hash
is `sha256:b6493f512bb6bee0774ad4304619287f7ca90d21f77e836f64bdb7abf47f5c79`;
range hashes are `sha256:46bdc5b6664e42132aa8e87735338c3d75cfa583e939ba7d96c015c9c54b0193`
and `sha256:7b5e9ef477696360898ab69d7e65204f31d3eeff34abc55b92fc4556aa994791`.

Candidate arms are the target solver policy, the fitted target policy, and a
weighted made-category argmax policy transferred from v4 profile 0 under
identity node IDs or certified decision-signature/action mapping. The final
arm is the same complete-policy transfer produced by
`solver_complete_policy_transfer.py`. The weighted made-category argmax is
the bounded source-fitted rule family tested here, transferred under both
declared mappings. Other source-fit rule families and deterministic baselines
are not included.

## Results

Signed deltas are candidate EV minus the target solver reference in chips:

| Target seat | Fixed opponent | Target solver | Target fit | Identity source-row argmax | Certified source-row argmax |
|---|---|---:|---:|---:|---:|
| 0 | target solver seat 1 | 42.68616061 | 42.40534229 (`-0.28081832`) | 45.95307911 (`+3.26691850`) | 45.95307911 (`+3.26691850`) |
| 1 | target solver seat 0 | 9.31383939 | 9.78541861 (`+0.47157922`) | 15.91105212 (`+6.59721273`) | 15.91105212 (`+6.59721273`) |

The mapping variants cover 20/20 target nodes and 80/80 combos. Their
per-combo action distributions match PR #700's saved diagnostic on all 80
vectors for each mapping. The certified source-row argmax frozen-profile
`strategy_hash` is `sha256:c91600ea453419b36c5089f9cf2c59549f0d9f2f0f5957c32ba751c284f02bec`;
the identity source-row argmax hash is
`sha256:08b1ca0a1ed4c4fb35bef905106822a056c586e4227fc0a61d3f8274a7bf1eea`.
PR #700's `complete_policy_hash` is a distinct artifact field. The checked
action-vector comparison is exact on all 80 vectors; it does not assert hash
equivalence.

At target node 15, the diagnostic actions differ on one of four combos. Under
these one-seat transfer policies, node 15 has zero compatible joint reach, so
the identity and certified mapping variants have the same root EV in this
specific frozen-opponent experiment. This is a context-specific result; it
does not make the node mapping discrepancy irrelevant in other policies or
contexts.

## Independent check and artifacts

`fixed_opponent_profile_eval.py` composes only the requested target seat and
leaves the opposing target policy unchanged. `pe-plo4-certify` evaluates each
composed complete policy on the same target tree and ranges. A separate Python
oracle enumerates all compatible weighted private-hand pairs and recursively
traverses the target policy from the root using each node's per-combo action
vector; it does not consume exported row EVs. Its root values agree with the
certifier within `7.11e-15` chips across all eight candidate/seat runs. The
oracle uses the repository Omaha terminal hand evaluator; traversal and root
aggregation are separate from `export_decision_rows()`.

The hash-indexed tree and full policy documents are in
`results/fixed-opponent-plo4-v1/`; the paired summary is
`fixed-opponent-root-ev-plo4-v1.json`. The index files bind every document's
SHA-256, byte length, tree hash and policy label.

Rebuild the research tools on a clean worktree:

```sh
rtk cmake --preset release -B build-economic
rtk cmake --build build-economic --target pe-plo4-lane-a pe-plo4-certify pe-strategy-rules -j 8
```

Generate the target solver and fitted-policy artifacts:

```sh
rtk python3 research/strategy_generalization/solver_policy_certification.py \
  research/strategy_generalization/fixtures/solver-plo4-profile-rows-v3.json \
  --lane-a build-economic/tools/pe-plo4-lane-a \
  --certify build-economic/tools/pe-plo4-certify \
  --strategy-rules build-economic/tools/pe-strategy-rules \
  --policy-artifact-dir results/fixed-opponent-plo4-v1/target-fit
```

Generate complete target and certified-transfer documents with
`solver_complete_policy_transfer.py --policy-artifact-dir ...`, then run
`fixed_opponent_profile_eval.py` with the persisted target manifest/policy,
candidate policy, one `--target-seat`, the two weighted ranges, and
`--max-iterations 64`. Each certifier invocation uses
`--tree-manifest <persisted-manifest> --frozen-strategy <one-seat-composed-policy>`,
the two range strings above, and `--max-iterations 64`. Candidate labels,
policy hashes, root values, and exhaustive-oracle values for all eight arms
are recorded in the paired JSON report. A checked-in test recomputes all
eight values from persisted policy and tree documents without a native binary.

## Limits

This is one bounded PLO4 board/range/tree and one source-to-target pair. It
does not establish population transfer or universal economic loss. It
separates fixed-opponent root EV from NashConv and local regret. The certified
mapping's complete-policy certificate artifact was generated before the
shared resolver refactor; PR #700's per-combo comparison matches the saved
complete-transfer policy exactly, but the full NashConv certificate has not
been regenerated with the resolver. Other source-fit rule families and
deterministic baseline arms remain outstanding.
