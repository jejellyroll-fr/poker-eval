# Safety selection root-EV audit

The audit reconstructs the frozen semantic candidates from the declared
source and donor policies. It checks their identities and held-out changed
cells, then uses the compatible-hand Python traversal to recompute each
candidate/opponent root EV. For referenced native certificates it also checks
the policy, tree and range identities and compares the native root value.
Training opponent documents are checked against their canonical hashes,
provenance and evaluation contexts. Native certificates must declare the
matching board, exact best-response mode and all legal deviations. Candidate
and certificate maps must have the expected entries.

The archived run covers 40 training and 10 held-out EV cells. All 10 held-out
cells reference a matching native certificate. The maximum difference from the
reported root EVs is zero in this run. Training cells have no additional native
certificate check in this audit. The traversal shares the project Omaha
ranker and range parser.

From the repository root, run

```sh
python3 research/strategy_generalization/audit_safety_root_ev.py \
  --report research/strategy_generalization/results/safety-semantic-holdout-v1/report.json
```

This checks the frozen retrospective evidence. It does not create prospective
test data or establish population safety.
