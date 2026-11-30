# Deep CFR and predictive discounted neural CFR

This is a research gate for [issue #343](https://github.com/jejellyroll-fr/poker-eval/issues/343), not a production solver mode. Deep CFR approximates cumulative counterfactual regrets and average strategies with neural networks; VR-DeepDCFR+ and VR-DeepPDCFR+ fit cumulative advantages with bootstrap targets, then add outcome sampling, discounting/clipping, and value-baseline variance reduction. These are separate model-free algorithms, not new tabular regret formulas.

## Sources and provenance

- Brown, Lerer, Gross, and Sandholm, [Deep Counterfactual Regret Minimization, ICML 2019](https://proceedings.mlr.press/v97/brown19b.html), [arXiv](https://arxiv.org/abs/1811.00164).
- Xu et al., [Deep (Predictive) Discounted Counterfactual Regret Minimization, AAAI 2026](https://arxiv.org/abs/2511.08174), [paper HTML](https://arxiv.org/html/2511.08174).
- Authors' implementation: [rpSebastian/DeepPDCFR](https://github.com/rpSebastian/DeepPDCFR), pinned for review at commit `9f156c9fcdac7f8c9bd0debf94c9432d222858d3` (`master`, 2026-03-01).

The pinned repository has no `LICENSE`/`COPYING` file and does not declare an explicit repository license. It also contains no trained checkpoint; the README asks users to train models and separately download a Flop matrix artifact. Its `requirements.txt` pins OpenSpiel 1.4 and TensorFlow 2.15.0 but leaves PyTorch, Sacred, pandas, and other dependencies unpinned. **Do not vendor, copy, redistribute, or integrate the reference implementation or its artifacts without an explicit license grant.** A clean-room reproduction from the papers remains possible, but this review does not claim one.

## What the paper reports

The paper evaluates eight OpenSpiel games with four random seeds and 95% confidence intervals for exploitability. It describes the training loop as four components: current-iteration outcome-sampled advantages, bootstrapped cumulative-advantage fitting, DCFR+/PDCFR+ discounting and clipping, and a value baseline to reduce variance. VR-DeepPDCFR+ additionally fits current advantages to predict the next strategy. The published settings include `alpha=2, gamma=2` for VR-DeepDCFR+ and `alpha=2.3, gamma=2` for VR-DeepPDCFR+; the paper's appendix carries the remaining per-algorithm budgets and network settings.

The large Flop Hold'em experiment reports average reward over 20,000 matches against five rule-based agents, using `10^8` sampled episodes and a buffer size of `10^7`. Those reward results are not exact best-response exploitability and do not certify PLO or NLHE equilibrium quality. The paper's own claim is scoped to its games, samples, agents, and assumptions.

## Architecture boundary

If research later justifies integration, keep training and inference behind optional adapters. The game/rules layer remains authoritative for information-set identity, legal actions, and action masks. A neural adapter may return a normalized approximate strategy plus model provenance; it must never be exposed as exact cumulative regret. Strategy export needs an explicit schema, game fingerprint, legal-action ordering, model hash, precision, and checkpoint iteration. Missing or incompatible weights must fail explicitly, with tabular solving available only as a separately selected mode.

The ordinary C solver must not depend on PyTorch, TensorFlow, OpenSpiel Python, replay-buffer packages, or model files. Any adapter should follow evidence from the paper's training path and a solver port, rather than adding neural work into the solver domain.

## Decision gate

**No-go for production integration.** The published method is large and training-intensive, the official repository has no explicit code license or frozen model artifact, and this issue's parity/resource criteria have not been reproduced in this project. Do not treat the paper's Flop Hold'em bot rewards as the required independent BR comparison.

The next research step is a clean-room, optional harness only after policy on source licensing is settled. It must pin the paper/code/config/dependency revisions, reproduce Deep CFR first on Kuhn/Leduc plus a third tractable game, then evaluate the two modern variants over the paper's four seeds. It must report networks, reservoirs/buffers, targets, importance correction, training steps and wall time, model/replay memory, inference/export time, exact BR where feasible, uncertainty for sampled estimates, and failures on held-out games. Before any production pilot, compare frozen strategy exports against the same independent BR on the #284 PLO4 river trees and time-to-target targets, with held-out boards/ranges and no train/test leakage.

This document records the review outcome; it does not mark issue #343 complete. No neural source or dependency is added to the production build.
