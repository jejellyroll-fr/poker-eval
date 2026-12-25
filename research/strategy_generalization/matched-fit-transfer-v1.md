# Matched target-fit versus source-transfer diagnostic (#555)

## Design and scope

This diagnostic pairs v4 source profile `plo4-solver-flush-quads-0` with v3
target profile `plo4-solver-two-raise-1`. They use the same declared PLO4
river tree family, 20 node/action signatures, target ranges, and node-local
action IDs. Made-category support is determined per node from the intersection
of categories present in source and target rows; it ranges from two to three
categories. The same deterministic weighted made-category EV argmax generator
is run on source rows and target rows. Per node, both candidates use the same
number of equality predicates (the shared categories), one feature, and zero
tuning attempts. Identity and certified node mapping are separate experiments;
the certified arm applies its declared action map before evaluating the
candidate and uses those same mapped choices for per-combo distributions.

The target-fit arm is fit and scored on the same target rows. It is an
**in-sample diagnostic control**, not held-out generalization evidence, and it
does not participate in held-out candidate selection. The target solver policy
is represented by frozen row action probabilities. We compare simplified
action choice with target conditional action EVs, keeping local regret (best
target action minus chosen action) and signed EV difference from target solver
frequencies separate.

## Neither solver profile is an equilibrium

Every figure below is relative to frozen production-solver profiles that have not
converged. The native exact certificates give a NashConv of 11.978816418136029
chips for the target profile `plo4-solver-two-raise-1` and 6.318258853713996
chips for the source profile `plo4-solver-flush-quads-0`. The production CFR lane
starts from unit reach and ignores the declared combo weights, so "regret" and
"signed EV delta" here are not measured against optimal play.

## Result

The 20 matched nodes have full candidate coverage under both mappings. Rule
budgets range from two to three predicates, matched within each node.
Target-fit local regret ranges from `0` to `1.629939993` chips. Source transfer
depends on the mapping arm:

| Mapping arm | Source-transfer and additional regret (chips) | Nodes above target fit | Equal | Below |
| --- | --- | --- | --- | --- |
| Certified decision signature (used by the certified policy) | `0` to `7.442930812` | 2 | 18 | 0 |
| Identity node ID (former numeric join) | `0` to `11.857092640` | 3 | 17 | 0 |

The larger identity-arm figure comes from joining target node 15 to source node
15, a pairing the certified mapping does not use. These are bounded per-node
findings for this argmax generator and profile pair, not an estimate over
boards, trees, positions or opponent populations.

Target-fit signed EV deltas from target solver frequencies range from
`+0.880443447` to `+41.209243639` chips across nodes. Under both node mappings,
source-transfer signed deltas range from `-2.248873841` to `+41.209243639`.
Signed EV deltas are not inferred from NashConv, and no root-level economic
loss is claimed. These are conditional action EVs on target rows, not
out-of-sample generalization estimates.

The report derives its certification status from the node comparisons: it is
`verified_exact_match` only when every target node resolves, uses the certified
source node and gives every combo the certified action. The certified
decision-signature resolver's per-combo action distributions
match all 20 regenerated policy nodes exactly in canonical-v2 evidence
(`solver-complete-policy-transfer-canonical-v2.json`): 20 exact matches, zero
mismatches, zero rejected nodes. The evidence records transferred strategy
hash `sha256:c91600ea453419b36c5089f9cf2c59549f0d9f2f0f5957c32ba751c284f02bec`.
This verifies the resolver against the regenerated deterministic category
rules; it does not add an independent performance baseline.

## Reproduction

The JSON report is generated from corrected v3/v4 row artifacts:

```sh
python3 research/strategy_generalization/matched_fit_transfer.py
python3 tests/test_strategy_matched_fit_transfer.py
```

Output: `results/matched-fit-transfer-plo4-v1.json`.
Certification input: the committed canonical-v2 complete-policy report above.

## Limitations

- This is a node-local river diagnostic, not composed policy evaluation.
- No fixed-opponent EV, root EV, NashConv, exploitability or BR claim is made.
- The selected v4→v3 pair has matching tree/action signatures and overlapping
  categories; other contexts can be unsupported.
- This does not provide solver-derived blocker-conditioned opponent policies.
- Only one generator family is compared; constant-action baselines,
  dominance/EV-aware baselines and integer scorecards are absent.
