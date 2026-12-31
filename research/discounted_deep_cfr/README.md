# Discounted neural CFR research

This directory starts the optional #343 replication. The numerical primitives cover the control-variate action estimator, traverser exploration, discounted bootstrap targets, predictive regret matching and strategy-loss weights. They are tested independently of any neural framework.

The specification is Xu et al., [Deep (Predictive) Discounted Counterfactual Regret Minimization, arXiv:2511.08174v1](https://arxiv.org/abs/2511.08174v1), Algorithms 1 and 2. For iteration `t`, the previous cumulative advantage is clipped at zero and multiplied by `(t-1)^alpha / ((t-1)^alpha + 1)` before adding the sampled advantage. The predictive variant adds a separately estimated instantaneous advantage when choosing the next policy. The baseline must be fixed before drawing the sampled action. Positive exploration support is required for traverser actions.

The authors' [reference repository](https://github.com/rpSebastian/DeepPDCFR) was inspected at `9f156c9fcdac7f8c9bd0debf94c9432d222858d3`. GitHub did not identify a license and the repository root contained no license file. No source from it is incorporated here. Obtain a license review before reusing its code. The optional OpenSpiel Deep CFR baseline is separately documented under `research/deep_cfr`.

Run the numerical tests with `python -m unittest research.discounted_deep_cfr.test_kernels`. The tests enumerate a one-step sampling distribution to check unbiasedness and verify the predictive update by hand. They do not validate a trained history-value network or establish convergence. The full replication still needs outcome-sampling traversal, history-value training, cumulative and instantaneous networks, average-policy export and independent evaluation.
