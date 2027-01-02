# Discounted neural CFR research

This directory starts the optional #343 replication. The numerical primitives cover the control-variate action estimator, traverser exploration, discounted bootstrap targets, predictive regret matching and strategy-loss weights. They are tested independently of any neural framework.

The specification is Xu et al., [Deep (Predictive) Discounted Counterfactual Regret Minimization, arXiv:2511.08174v1](https://arxiv.org/abs/2511.08174v1), Algorithms 1 and 2. For iteration `t`, the previous cumulative advantage is clipped at zero and multiplied by `(t-1)^alpha / ((t-1)^alpha + 1)` before adding the sampled advantage. The predictive variant adds a separately estimated instantaneous advantage when choosing the next policy. The baseline must be fixed before drawing the sampled action. Positive exploration support is required for traverser actions.

The authors' [reference repository](https://github.com/rpSebastian/DeepPDCFR) was inspected at `9f156c9fcdac7f8c9bd0debf94c9432d222858d3`. GitHub did not identify a license and the repository root contained no license file. No source from it is incorporated here. Obtain a license review before reusing its code. The optional OpenSpiel Deep CFR baseline is separately documented under `research/deep_cfr`.

Run the numerical tests with `python -m unittest research.discounted_deep_cfr.test_kernels`. The tests enumerate a one-step sampling distribution to check unbiasedness and verify the predictive update by hand. The CI advantage oracle also enumerates complete trajectories in a hidden-chance game and compares conditional sampled advantages with an independent full-tree calculation for both players, using zero and imperfect baselines. This checks the estimator on that fixture, including multiple decisions and hidden histories.

## Bounded neural experiment

The [paper-alpha comparison](paper_alpha_comparison.md) records separate
discount exponents for the two variants and an independently audited archive.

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

## Matched-alpha small-game comparison

`compare.py` requires a new output directory. Choose a new path for each
experiment to preserve earlier summaries and policy exports. Seeds and
variants must be unique within a comparison.

The [48-run snapshot](results/small-game-matched-alpha-v1.json) uses the
corrected strategy sampling, alpha 2 for both variants, 20 iterations, 40
trajectories per player per iteration and four seeds. Other budgets use the
runner defaults. The [independent sequence-form audit](results/small-game-matched-alpha-audit-v1.json)
checks every exported policy hash and solves both best-response LPs. The
largest absolute difference from OpenSpiel exploitability was 1.05e-7.
The snapshot records the OpenSpiel binary hash because the local source build
had no installed distribution version metadata.

| Game | Discounted learned | Discounted zero | Predictive learned | Predictive zero |
| --- | ---: | ---: | ---: | ---: |
| Kuhn | 0.08777 | 0.11983 | 0.11804 | 0.13671 |
| Leduc | 0.16745 | 0.19093 | 0.15983 | 0.16291 |
| Liar's Dice, one die and three sides | 0.40494 | 0.43311 | 0.47354 | 0.40821 |

Values are median normalized exploitability, lower is better. Median learned
to zero root variance ratios were 0.919, 1.005 and 0.912 respectively, with
variance reduced in 14/16, 3/16 and 15/16 fixed-policy comparisons. Median
training times were 0.454, 1.235 and 0.672 seconds, and peak process RSS
medians were 279.1, 306.5 and 282.8 MiB on the recorded host. These small
budgets do not reproduce the paper's convergence curves or establish a
consistent predictive or variance-reduction advantage. Production remains
no-go pending larger independent experiments.

To regenerate and audit the frozen exports with the optional dependencies
installed, run from the repository root.

```sh
python research/discounted_deep_cfr/compare.py --output /tmp/discounted-matched \
  --alpha 2 --iterations 20 --traversals 40
python research/discounted_deep_cfr/audit_exports.py --results /tmp/discounted-matched
python -m unittest research.discounted_deep_cfr.test_audit_exports
```

### Regret matching fallback

The paper's Table 2 enables argmax fallback. The runner also supports
`--regret-fallback argmax` to select the largest raw advantage when all
advantages are nonpositive. Ties use the first legal action in the supplied
order. The default remains `uniform` for compatibility with the earlier
snapshots. Use `--epsilon 0.6` for the paper's exploration coefficient.
The paper uses alpha 2 for discounted and 2.3 for predictive; a shared alpha
isolates prediction in the matched comparison. Network training and budgets
still differ from the paper.

The paired [uniform](results/uniform-control-eps06-v1.json) and
[argmax](results/argmax-eps06-v1.json) experiments hold epsilon at 0.6,
alpha at 2, and use the same four seeds and 20 × 40 training budget.
Independent LP audits cover all 96 policies
([uniform](results/uniform-control-eps06-audit-v1.json),
[argmax](results/argmax-eps06-audit-v1.json)). The largest absolute
exploitability discrepancy was 1.06e-7.

The entries below are median normalized exploitability, shown as
uniform / argmax. Lower is better.

| Game | Discounted learned | Discounted zero | Predictive learned | Predictive zero |
| --- | ---: | ---: | ---: | ---: |
| Kuhn | 0.11116 / 0.11534 | 0.14001 / 0.12644 | 0.11859 / 0.11914 | 0.12452 / 0.09129 |
| Leduc | 0.22391 / 0.15675 | 0.17839 / 0.14767 | 0.18068 / 0.15211 | 0.16701 / 0.17149 |
| Liar's Dice | 0.43274 / 0.46186 | 0.45188 / 0.51469 | 0.50313 / 0.52649 | 0.41901 / 0.47958 |

These short runs show mixed effects across games. Four seeds do not establish
statistical significance or a production recommendation.

```sh
python research/discounted_deep_cfr/compare.py --output /tmp/argmax \
  --alpha 2 --epsilon 0.6 --regret-fallback argmax --iterations 20 --traversals 40
python research/discounted_deep_cfr/audit_exports.py --results /tmp/argmax
```

### Predictive network reinitialization

The paper enables reinitialization of the instantaneous advantage network.
The optional `--reset-instant` starts each fit with a fresh network and Adam
state after collecting trajectories using the previous prediction. The
cumulative network remains warm-started.

The [24-run snapshot](results/reset-instant-v1.json) compares this setting
with the warm-started predictive runs in the preceding argmax experiment.
Both use alpha 2, epsilon 0.6, four seeds and the same training budget.
The [independent audit](results/reset-instant-audit-v1.json) checked all
24 exports, with a maximum exploitability discrepancy of 5.21e-8.

| Game | Learned baseline, warm / reset | Zero baseline, warm / reset |
| --- | ---: | ---: |
| Kuhn | 0.11914 / 0.12521 | 0.09129 / 0.11631 |
| Leduc | 0.15211 / 0.16909 | 0.17149 / 0.19656 |
| Liar's Dice | 0.52649 / 0.50165 | 0.47958 / 0.44501 |

Values are median normalized exploitability. Resetting helped on this
Liar's Dice fixture and worsened the Kuhn and Leduc medians. These short
runs do not establish a general advantage.

```sh
python research/discounted_deep_cfr/compare.py --output /tmp/reset-instant \
  --variants predictive --alpha 2 --epsilon 0.6 --regret-fallback argmax \
  --reset-instant --iterations 20 --traversals 40
python research/discounted_deep_cfr/audit_exports.py --results /tmp/reset-instant
```

### Network depth

The paper reports three hidden layers. The optional `--hidden-layers 3`
applies that depth to the advantage, prediction, average-policy and history
value networks. The default remains two layers for earlier experiments.
The [48-run snapshot](results/depth3-v1.json) uses alpha 2, epsilon 0.6,
argmax fallback and reinitialized predictive networks. The
[independent audit](results/depth3-audit-v1.json) checked all exports with
maximum exploitability discrepancy 8.67e-8.

| Game | Discounted learned | Discounted zero | Predictive learned | Predictive zero |
| --- | ---: | ---: | ---: | ---: |
| Kuhn | 0.12147 | 0.15493 | 0.14812 | 0.14869 |
| Leduc | 0.17074 | 0.14040 | 0.18120 | 0.20109 |
| Liar's Dice | 0.50911 | 0.59203 | 0.49288 | 0.43252 |

These are median normalized exploitabilities. The corresponding two-layer
controls are in the argmax and reset-instant tables above. The extra layer
does not consistently improve these short runs. The paper's full training
budget and network initialization are still unreplicated.

```sh
python research/discounted_deep_cfr/compare.py --output /tmp/depth3 \
  --alpha 2 --epsilon 0.6 --regret-fallback argmax --reset-instant \
  --hidden-layers 3 --iterations 20 --traversals 40
python research/discounted_deep_cfr/audit_exports.py --results /tmp/depth3
```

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
