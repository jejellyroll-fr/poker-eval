# Safety-constrained economic selection

The offline selector chooses a distribution over complete frozen policies. A policy is sampled once before a hand and remains fixed for the hand. It maximizes prior-weighted root EV in chips over the declared finite opponent family.

## Constraints and certificates

The API `solve(matrix, prior, constraints)` accepts `max_regret` against the best candidate for each model, `min_ev` against a named frozen opponent, and `max_downside` relative to a named reference policy against a named opponent. All become model-specific EV floors. The prior must cover exactly the model IDs and sum to one within 1e-12 before normalization. Finite binary64 inputs are converted to exact rationals. The solver uses exhaustive bounded vertex enumeration on the compact probability simplex, and checks a feasible primal against a dual upper bound with zero exact gap. An infeasible result means no feasible vertex exists. There is no unbounded objective on this simplex. Inputs above twelve candidates or models, or beyond the enumeration budget, are rejected.

The reported dual multipliers correspond to EV floors. With nominal values n[c], EVs E[c,m], floors f[m] and nonnegative multipliers y[m], the upper bound is z - sum(y[m] f[m]) provided z >= n[c] + sum(y[m] E[c,m]) for every candidate. The verifier checks these inequalities and equality with the primal value.

The comparison API `evaluate` accepts probabilities for known candidates only. Their sum must be one within 1e-12, and rounding within that tolerance is normalized. Downside comparisons require a known reference and a nonempty, unique list of known adverse models.

## Reproduce

From the repository root:

```sh
python3 research/strategy_generalization/safety_constrained_selection.py \\
  --matrix research/strategy_generalization/results/hybrid-policy-discovery-v4-registry-v2/hybrid-policy-ev-matrix-v4.json \\
  --config research/strategy_generalization/fixtures/safety-constrained-selection-v1.json \\
  --output /tmp/safety-selection-report.json
python3 -m unittest discover -s tests/game_theory -p test_safety_constrained_selection.py
```

The configuration pins the matrix SHA-256, priors, thresholds and reference. The loader verifies the native certificate bindings for hybrid rows and records the source-policy row scope and policy hashes. The report binds the configuration digest, matrix digest, model and candidate hashes. The thresholds are illustrative research scenarios and have no production approval.

## Results and frontier

On the frozen v4 matrix, uniform model-ID weighting selects A at 19.454238 chips nominal EV and 0.815635 worst regret. Pure minimax also selects A. Mixed minimax achieves 0.534682 worst regret at 19.413887 nominal EV. The 0.6 regret cap selects a mixture of A and none at approximately 19.423268 chips. The joint scenario is feasible with the same mixture. The 0.1 cap is infeasible. Stress weighting changes nominal values and is reported separately.

The frontier uses three coordinates, nominal EV to maximize, maximum regret to minimize, and maximum nonnegative downside relative to A over the named stress models to minimize. The report gives generators of the convex upper image. Take their convex hull and add the positive risk rays and negative EV ray; its efficient boundary is the full finite-family Pareto frontier. Pairwise dominated generators are removed, though convex redundancy can remain. Every generator includes a policy distribution. This construction allows interpolation of complete-policy distributions.

## Scope

The matrix is retrospective and contains one declared context. No strictly held-out context is available in this report, so the selections have no demonstrated prospective performance. Model-ID priors can overweight behaviorally equivalent opponents. Guarantees cover only the frozen candidates, opponents and verified root evaluations. They do not establish population calibration, unrestricted best-response safety or poker equilibrium.
