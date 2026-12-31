# Discounted neural CFR research

This directory starts the optional #343 replication. The numerical primitives cover the control-variate action estimator, traverser exploration, discounted bootstrap targets, predictive regret matching and strategy-loss weights. They are tested independently of any neural framework.

The specification is Xu et al., [Deep (Predictive) Discounted Counterfactual Regret Minimization, arXiv:2511.08174v1](https://arxiv.org/abs/2511.08174v1), Algorithms 1 and 2. For iteration `t`, the previous cumulative advantage is clipped at zero and multiplied by `(t-1)^alpha / ((t-1)^alpha + 1)` before adding the sampled advantage. The predictive variant adds a separately estimated instantaneous advantage when choosing the next policy. The baseline must be fixed before drawing the sampled action. Positive exploration support is required for traverser actions.

The authors' [reference repository](https://github.com/rpSebastian/DeepPDCFR) was inspected at `9f156c9fcdac7f8c9bd0debf94c9432d222858d3`. GitHub did not identify a license and the repository root contained no license file. No source from it is incorporated here. Obtain a license review before reusing its code. The optional OpenSpiel Deep CFR baseline is separately documented under `research/deep_cfr`.

Run the numerical tests with `python -m unittest research.discounted_deep_cfr.test_kernels`. The tests enumerate a one-step sampling distribution to check unbiasedness and verify the predictive update by hand.

## Bounded neural experiment

The runner adds outcome sampling, a training-only history-value network, per-player cumulative and optional instantaneous advantage networks, and an average-policy network. It uses a circular history-value buffer, per-iteration advantage samples and a reservoir for strategy samples. Utilities are divided by the largest absolute game utility bound during training. Exact exploitability is reported in both original and normalized units.

```sh
sh research/discounted_deep_cfr/run.sh --variant predictive --iterations 20 --variance-check
python -m unittest research.discounted_deep_cfr.test_kernels research.discounted_deep_cfr.test_reproduce
python research/discounted_deep_cfr/compare.py --output /tmp/discounted-comparison
```

`--baseline zero` disables the learned control variate for an ablation. `--variance-check` enumerates root-estimator moments under the final fixed strategy with both zero and learned baselines. It measures root-return variance, which can increase when the learned baseline is inaccurate. The comparison script uses separate processes, four seeds and three games by default. It records policy hashes, costs and exact best-response exploitability.

The history-value network uses a full-history index built by enumerating the tree. The index is saved in `models.pt`, and the `--max-nodes` limit bounds this experiment. Policies use information-state tensors and legal-action masks. The networks warm-start between iterations. The checkpoint contains inference weights and the history index, with no optimizer or replay state for resuming training.

This is a small-game experimental implementation. It does not reproduce the paper's training budgets, establish convergence or support a production PLO integration. Compare variants and ablations under equal budgets before considering a larger pilot. The local OpenSpiel and PyTorch smoke tests use a newer PyTorch than the pinned Docker image, which requires separate validation.

Strategy samples are weighted by the inverse of the traverser's sampled
prefix reach. This removes the traverser's exploratory visitation bias while
retaining the opponent's own realization reach.

## Historical local smoke comparison, 31 December 2026

The snapshot below predates the sampling-reach correction. Its exported
policies and exploitability values are visitation-biased and cannot validate
the corrected implementation. Repeat the comparison before drawing conclusions.

The [snapshot](results/smoke-20261231.json) contains 48 runs on Apple M5 arm64 with OpenSpiel 1.2 and PyTorch 2.7.1. Each run used 10 iterations and 20 trajectories per player per iteration. Four seeds were used for each variant and baseline. The table gives median normalized exploitability, where lower is better.

| Game | Discounted, learned | Discounted, zero | Predictive, learned | Predictive, zero |
| --- | ---: | ---: | ---: | ---: |
| Kuhn | 0.1658 | 0.1615 | 0.1648 | 0.1491 |
| Leduc | 0.1474 | 0.2149 | 0.1506 | 0.1529 |
| Liar's Dice, one die and three sides | 0.4262 | 0.4717 | 0.4963 | 0.5099 |

Across both variants, seeds and players, the median learned-to-zero root-estimator variance ratio was 0.942 for Kuhn, 1.001 for Leduc and 0.977 for Liar's Dice. The learned baseline reduced variance in 11, 6 and 13 of the 16 comparisons respectively. Each pair uses the same fixed final strategy. These measurements do not show consistent variance reduction.

The predictive and discounted defaults use different alpha values. The table therefore cannot isolate prediction alone. The short budgets, local background load and full-history indexing limit interpretation. **No-go for production integration** until larger independent replications, controlled ablations and held-out poker evaluations establish a useful quality and resource tradeoff. The pinned Docker runtime remains untested locally.

## Bounded PLO4 pilot

`reproduce_plo4.py` uses the private-card-safe tensor adapter for the weighted
PLO4 one-street oracle. The discounted and predictive variants use the same
alpha and step budgets. Each run restores its average-policy checkpoint and
compares the exported policy against the independent sequence-form LP.

```sh
f=research/sequence_form/fixtures/weighted_plo4_showdown_v1.json
python research/discounted_deep_cfr/reproduce_plo4.py --fixture "$f" \
  --street turn --variant predictive --baseline learned --variance-check \
  --seed 1 --output /tmp/plo4-predictive-turn
python -m unittest research.discounted_deep_cfr.test_plo4
```

The [snapshot](results/plo4-bounded-v1.json) contains 24 runs over turn and
river, both variants, learned and zero baselines, and three seeds. Defaults
were 10 iterations, 20 traversals per player, three training and value steps,
30 average steps, batch size 8, hidden size 32 and alpha 2.0. The table gives
mean normalized exploitability and sample standard deviation.

| Street | Variant | Learned | Zero |
| --- | --- | ---: | ---: |
| Turn | Discounted | 0.136106 ± 0.031106 | 0.131779 ± 0.026219 |
| Turn | Predictive | 0.123053 ± 0.021281 | 0.122946 ± 0.019958 |
| River | Discounted | 0.130725 ± 0.033211 | 0.127188 ± 0.030324 |
| River | Predictive | 0.118242 ± 0.025763 | 0.117786 ± 0.024897 |

All 24 policies agreed with the LP within 1e-6. The game has fixed bet units
and one betting street. Each street was trained separately, so these results
do not measure transfer across PLO boards. Both variants remain **no-go for
production** pending broader independent validation and resource comparisons.
