# Safety selection across two PLO4 contexts

This exploratory experiment fits complete-policy mixtures on the historical
PLO4 river context and scores the frozen weights on a distinct board and tree.
The candidate rules use made-hand bands and changes in the most probable
action family. A matching cell receives the donor's full distribution.
The donor is a transferred policy in each context, with different source
profiles. The second context has two opponent policies.

The bands and illustrative caps were developed after inspecting the contexts.
The experiment therefore provides a retrospective diagnostic. The training
prior weights the eight historical model IDs equally. Regret is measured
against the best candidate rule for each model in the same context.
The joint constraints also limit downside against two named training stress
models relative to the unchanged policy. Those stress models have no direct
held-out counterparts, so the report gives downside against the unchanged
policy on each available held-out opponent.

The supplemental [audit](results/safety-semantic-audit-v1/report.json) checks
the three baselines, evaluates uniform and point-mass priors, and includes
generators for the uniform-prior EV, downside and regret frontier. Its
illustrative target-solver EV floor is the unchanged policy's training EV
minus 0.5 chips. The floor is enforced in the supplemental constrained fits.
No selection is designated for production.

The 0.1- and 0.6-chip regret caps are infeasible on the training matrix.
The 1.5-chip cap and the corresponding joint scenario are feasible. Their
selected rule changes no held-out cells, although other candidate rules do.
The resulting held-out regrets are approximately 0.025 and 0.156 chips.
These results do not establish prospective safety.

The report includes nominal, pure minimax, mixed minimax and constrained
training selections. Optimal constrained selections carry exact rational
primal/dual checks. Both Python traversals evaluate every held-out candidate.
Native certificates are bound by policy hash, including the additional
policies under the result directory and the unchanged policies in
`hybrid-semantic-transfer-v1`. Training values remain Python evaluations.
Each attached native certificate is checked against the current joint policy
and seat-one EV, including exactness and convergence. Reproduction checks
policy identities exactly and permits up to 1e-8 chips absolute or 1e-12
relative EV drift. Frozen solutions are checked using the frozen matrix.

## Reproduce

```sh
python3 research/strategy_generalization/safety_semantic_holdout.py \
  --output /tmp/safety-semantic-report.json
python3 -m unittest discover -s tests/game_theory -p test_safety_semantic_holdout.py
python3 research/strategy_generalization/safety_semantic_audit.py \
  --output /tmp/safety-semantic-audit.json
```

The output path must be new. To export additional joint policies needing native
certification, pass `--export-dir /tmp/new-policy-directory`. Use the tree
manifest and ordered ranges documented in [the semantic transfer experiment](hybrid_semantic_transfer.md).
The certificate filename is the policy's SHA-256 without the `sha256:` prefix.

## Audit the frozen arithmetic

The following command checks the training matrix digest, exact constrained
primal/dual certificates, infeasible scenarios and the held-out score arithmetic
for all selections. It also checks the pure baseline choices and independently
certifies the mixed minimax objective and its nominal-EV tie-break. It uses the
frozen matrices and weights. It does not
re-evaluate the source policies or native certificates.

```sh
python3 research/strategy_generalization/audit_safety_frozen_scores.py \
  --report research/strategy_generalization/results/safety-semantic-holdout-v1/report.json
python3 -m unittest discover -s tests/game_theory -p test_audit_safety_frozen_scores.py
```
