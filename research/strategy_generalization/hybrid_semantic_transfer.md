# Hybrid semantic transfer experiment

Policy EV cross-checks use a separate five-card Omaha ranker in the second
traversal. The range parser and tree manifest are shared inputs.

This retrospective experiment extends the bounded PLO4 hybrid analysis with
one category and action-transition rule. The reference is the frozen solver
policy and the donor is its certified-transfer policy. The candidate rules
use the exact made-hand category, the ordered legal action signature and the
change in the most probable action. A rule copies the complete donor action
distribution only at matching seat-1 cells. Ties in action probability use
the first legal action.

Rules are selected on the historical training context by maximum worst
root-EV improvement across its eight frozen opponents, then mean improvement.
The unchanged policy is included. The selected rule is applied without
refitting to a distinct board and tree. Its donor was produced from a different
source profile, so this is a limited transfer diagnostic.

The selected rule changes no cells on the second context. Its EV difference
is zero against both available opponents. This provides no evidence of
successful transfer. The two Python traversals agree with native exact
certificates for the four held-out baseline and selected joint policies.
The certificates establish evaluation of the declared game, not equilibrium
quality or population profitability.

## Reproduce

Run from the repository root with a built `pe-plo4-certify` executable.
Use a new policy directory when regenerating the experiment.

```sh
data=research/strategy_generalization/results/hybrid-semantic-transfer-v1
manifest=research/strategy_generalization/results/fixed-opponent-plo4-v1/canonical-transfer-v2/artifact-dc8a034d4bde9ffc7f44ae5e-tree-manifest.json
range0='AcAdKsQd:2,AsKhJdJh:1,KcKdTs9h:0.5,8c8d6h6s:1'
range1='AsAdQcQs:1,KhKcJcJd:2,TdTs8s8h:1,6c6d4h4s:0.5'
python3 research/strategy_generalization/hybrid_semantic_transfer.py \
  --range0 "$range0" --range1 "$range1" \
  --policies-dir /tmp/hybrid-policies --output /tmp/hybrid-report.json
python3 research/strategy_generalization/verify_hybrid_semantic_native.py \
  --report "$data/report.json" --directory "$data" --output /tmp/native-check.json
python3 -m unittest discover -s tests/game_theory -p test_hybrid_semantic_transfer.py
```

For fresh native certificates, invoke `pe-plo4-certify` with
`--tree-manifest "$manifest" --frozen-strategy /tmp/hybrid-policies/NAME.json
--range0 "$range0" --range1 "$range1"` for each of the four policy names.
Place the generated policies and certificates under `policies/` and
`certificates/` beside the regenerated report, then run the native verifier
against that directory. Certificate file digests depend on the input paths.
