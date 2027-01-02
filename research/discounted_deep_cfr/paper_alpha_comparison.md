# Bounded comparison with the paper's discount exponents

The [paper's Table 2](https://arxiv.org/html/2511.08174v1) uses alpha 2 for
VR-DeepDCFR+ and 2.3 for VR-DeepPDCFR+, with gamma 2 and epsilon 0.6.
The comparison supports separate exponents through `--predictive-alpha`.
Omitting that option preserves the shared-alpha ablation.

The [archive](results/paper-alpha-bounded-v1.json.gz) contains all 36 policies,
their configurations and the comparison summary. It uses three seeds,
30 iterations, 80 traversals per player per iteration, three hidden layers
of width 64, argmax fallback and reinitialized predictive networks.
The optimizer step counts, batch size and buffer capacity are deliberately
bounded. The paper reports 750 advantage steps, 10,000 history-value steps,
5,000 average-policy steps, batches of 2,048 and buffers of one million.
The campaign does not reproduce the paper's full training budget.

Median normalized exploitability, where lower is better

| Game | Discounted learned | Discounted zero | Predictive learned | Predictive zero |
| --- | ---: | ---: | ---: | ---: |
| Kuhn | 0.07265 | 0.08245 | 0.06863 | 0.08294 |
| Leduc | 0.15563 | 0.14069 | 0.16728 | 0.16163 |
| Liar's Dice | 0.39251 | 0.37737 | 0.35482 | 0.40759 |

The independent sequence-form audit recomputed all 36 exploitabilities.
The largest absolute difference was 2.23e-7 chips. Variant comparisons
include the different exponents, so they cannot isolate the effect of
prediction alone. Three seeds and these budgets do not establish the
published convergence curves or a production advantage.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
R=research/discounted_deep_cfr
python "$R/compare.py" --output /tmp/paper-alpha-run --alpha 2 --predictive-alpha 2.3 \
  --epsilon 0.6 --regret-fallback argmax --reset-instant --hidden-layers 3 \
  --hidden-size 64 --iterations 30 --traversals 80 --train-steps 10 \
  --value-steps 10 --average-steps 100 --batch-size 64 --seeds 1 2 3
python "$R/audit_exports.py" --results /tmp/paper-alpha-run
python "$R/paper_archive.py" --pack /tmp/paper-alpha-run --output /tmp/paper-alpha.json.gz
python "$R/paper_archive.py" --audit /tmp/paper-alpha.json.gz
python -m unittest research.discounted_deep_cfr.test_compare research.discounted_deep_cfr.test_paper_archive
```

The archive excludes network checkpoints. Its audit checks policy hashes,
configuration identities and independent best-response values.

## Matched exponent control

The [predictive control](results/paper-alpha-matched-predictive-v2.json.gz)
reruns predictive training with alpha 2, matching the discounted arm. The
[paired summary](results/paper-alpha-matched-summary-v2.json) checks the
software environment and settings and reports medians, minima, maxima and
spreads for quality and recorded resources. Separate inference time,
replay-buffer bytes and model-only bytes were unavailable.

| Game | Discounted learned | Predictive learned | Discounted zero | Predictive zero |
| --- | ---: | ---: | ---: | ---: |
| Kuhn | 0.07265 | 0.07824 | 0.08245 | 0.08745 |
| Leduc | 0.15563 | 0.14834 | 0.14069 | 0.15658 |
| Liar's Dice | 0.39251 | 0.41291 | 0.37737 | 0.37741 |

These are median normalized exploitabilities over three seeds. The control
uses the same bounded budget and does not establish a general advantage.
The archived runs predate separate policy-export forward timings and replay
and model parameter size estimates. New runs record these in each report and
comparison row. Forward time covers exported average-policy inference only.
Replay estimates count Python objects once per buffer and exclude allocator
overhead outside those objects. Parameter bytes exclude optimizer state.

```sh
R=research/discounted_deep_cfr
python "$R/compare.py" --output /tmp/paper-alpha-control --alpha 2 --predictive-alpha 2 \
  --epsilon 0.6 --regret-fallback argmax --reset-instant --hidden-layers 3 \
  --hidden-size 64 --iterations 30 --traversals 80 --train-steps 10 \
  --value-steps 10 --average-steps 100 --batch-size 64 --seeds 1 2 3 --variants predictive
python "$R/paper_archive.py" --pack /tmp/paper-alpha-control --output /tmp/paper-control.json.gz
python "$R/paper_archive.py" --audit /tmp/paper-control.json.gz
python -m research.discounted_deep_cfr.paper_matched_summary \
  --discounted "$R/results/paper-alpha-bounded-v1.json.gz" \
  --predictive /tmp/paper-control.json.gz --output /tmp/paper-matched-summary.json
```

### Paired quality by seed

The [paired quality report](results/paper-alpha-paired-quality-v1.json)
compares the same three seeds at alpha 2. Each difference is the candidate's
normalized exploitability minus the reference's. The report retains individual
seed values, the median and range of differences, and the number of seeds
favoring the candidate. A negative difference favors the candidate.

For learned baselines, predictive improved on discounted in 0/3 Kuhn,
2/3 Leduc and 1/3 Liar's Dice seeds. These observations describe the bounded
runs and do not establish statistical significance. Matching seed numbers
does not guarantee identical sampled trajectories.

```sh
R=research/discounted_deep_cfr
python -m research.discounted_deep_cfr.paired_quality \
  --discounted "$R/results/paper-alpha-bounded-v1.json.gz" \
  --predictive "$R/results/paper-alpha-matched-predictive-v2.json.gz" \
  --output /tmp/paper-alpha-paired-quality.json
python -m unittest research.discounted_deep_cfr.test_paired_quality
```
