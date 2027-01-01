# Safety selection on held-out opponent behaviors

This retrospective experiment extends the [safety selector](safety_constrained_selection.md)
with leave-one-behavior-group-out evaluation. Registry aliases with the same
behavioral hash stay in the same fold. The training prior assigns equal mass
to behavior groups, then divides that mass among their aliases. The selector
maximizes nominal EV subject to a fixed regret cap on training models. It
freezes the complete-policy mixture before scoring the omitted group.

The [report](results/safety-behavior-holdout-v1/report.json) records training
certificates, infeasible folds, held-out EV and regret, cap violations and
the delta against the training-selected nominal pure policy. Means cover
scored groups only. They are unavailable when no fold is feasible.

On the frozen v4 matrix, the 0.6-chip cap is feasible in all eight training
folds and is exceeded in two held-out groups. The 0.1-chip cap is infeasible
in all eight training folds. No held-out score is assigned to those folds.
The experiment holds out behaviors from one retrospectively selected context.
It cannot establish transfer to new boards, population frequencies or safety
against unlisted opponents.

```sh
python3 research/strategy_generalization/cross_validate_safety_selection.py \
  --matrix research/strategy_generalization/results/hybrid-policy-discovery-v4-registry-v2/hybrid-policy-ev-matrix-v4.json \
  --output /tmp/safety-behavior-holdout.json
python3 -m unittest discover -s tests -p test_safety_behavior_holdout.py
```
