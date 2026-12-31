# Learned predictive CFR+ averaging pilot

Issue #342. This pilot implements a separately trained research policy for
DPCFR+ averaging. It does not reuse the published DDCFR checkpoint as a
predictive policy. The [ICLR paper](https://proceedings.iclr.cc/paper_files/paper/2024/file/a89331e2ecbbd9d9618bc94717a91155-Paper-Conference.pdf)
Appendix H describes learning the PCFR+ averaging schedule. PDCFR+ is a
different algorithm that also discounts regret.

## Method

The reference uses OpenSpiel game rules and exact best-response exploitability.
It alternates player updates, uses predictive regret matching with nonnegative
regret accumulation, and weights the previous average by
`((t - 1) / t) ** gamma` at one-based iteration `t`. The current strategy
contribution is then added using own reach and chance reach. Prediction is the
negative previous utility advantage. The reference is independent Python code
and has not been validated for bitwise or trajectory parity with the native
solver.

Every ten iterations, a two-leaf decision tree selects gamma from a bounded
range using progress or the log ratio of current to initial exploitability.
The deterministic search evaluates constant policies and a fixed grid of
thresholds and leaf values on Kuhn. It minimizes mean log exploitability at
the ten-iteration checkpoints. Leduc is held out from selection. The model
and each executed schedule have separate hashes. The schedule can be replayed
from a prefix and its checkpoints verified. Replay rebuilds the state rather
than loading a serialized native checkpoint.

## Reproduce

Use an isolated Python environment on Linux or macOS with the versions in
`requirements-dpcfr.txt`.

```sh
python3 -m pip install -r research/learned_schedules/requirements-dpcfr.txt
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python3 -m unittest tests.test_dpcfr_pilot -v
python3 -m research.learned_schedules.dpcfr \
  --train-iterations 100 --test-iterations 50 --verify-replay \
  --export-model /tmp/gamma.json --output /tmp/dpcfr.json
```

To evaluate a frozen model, supply both `--model` and `--model-sha256` with
the canonical model hash from the training report. Invalid models and hash
mismatches are rejected. The output retains candidate scores, schedules,
curves, source hashes and timing components. A frozen-model run omits training
cost, which must be obtained from the original training report.

## Interpretation

The reported target is exploitability 0.001. Target times are observed only
at the ten-iteration checkpoints. They include setup and initial BR.
Training is reported separately and amortized over the two evaluated games
when training is performed. Solve and BR timings are also separate. A missing target
time is censored. Peak RSS is for the entire process. A single run is not
evidence of a stable speedup.

The fixed PCFR+ comparator uses the same predictive updates and gamma 2.
The small-game pilot uses nonpredictive discounted updates for its HS15/30
comparators. The historical PLO4 transfer uses predictive updates with
decreasing gamma for those labels. The matched experiment below separates
HS-PCFR+ from HS-DCFR explicitly. The native solver remains unchanged. This pilot does not
establish native dynamic-gamma support, native parity, or a gain on PLO4.
Independent native validation remains necessary.

## Measured pilot

The [training and evaluation report](results/dpcfr-pilot-v1.json) records
100 training iterations, 50 evaluation iterations and a separately exported
[model](results/dpcfr-gamma-v1.json). The selected policy uses gamma 2 until
the log exploitability ratio reaches -2, then gamma 20. Both learned runs
passed replay at all five checkpoints.

| Game | Learned | Fixed PCFR+ | HS15 | HS30 |
|---|---:|---:|---:|---:|
| Kuhn | 3.32e-7 | 2.26e-4 | 1.72e-7 | 4.19e-7 |
| Leduc | 0.04234 | 0.04234 | 0.05396 | 0.07802 |

Values are exploitability at iteration 50. The held-out Leduc run never
selected gamma 20 and missed the 0.001 target for every comparator. The
pilot does not demonstrate a held-out benefit. No go for native integration
on this evidence. Training took approximately 1.16 seconds on the measured
host. The report separates inference, solve and BR costs.

## Dependency license review

The pilot uses OpenSpiel 2.0.2 (Apache-2.0) for game rules and BR.
Installed NumPy and SciPy package metadata declares BSD-compatible and
additional permissive component licenses. No upstream model is redistributed
by this pilot. Review the pinned dependency licenses before distribution.

## Frozen-policy PLO4 transfer

`plo4_transfer` applies the Kuhn-selected policy without retraining to five
bounded, weighted PLO4 river games derived from the #284 board fixtures. Each
player has eight sampled private hands, with incompatible deals removed.
The tree permits check, one fixed bet, fold and call. It does not reproduce
the full native #284 action trees or ranges.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -m \
  research.learned_schedules.plo4_transfer --horizon 50 --hands 8 \
  --output /tmp/dpcfr-plo4.json
python3 -m unittest tests.test_dpcfr_plo4_transfer -v
```

The frozen model hash is checked before evaluation. All four schedules share
the same traversal and independent rational best-response oracle. The oracle
reports NashConv divided by two as exploitability. Tests compare it against
exhaustive pure responses on a smaller game and compare the first regret
update with an independent action-difference traversal. Learned schedules are
replayed and checked at every checkpoint.

The [transfer report](results/dpcfr-plo4-transfer-v1.json) records setup,
initial BR, solve, checkpoint BR, inference and end-to-end costs. Target times
exclude setup and training and are sampled every ten iterations. Training
cost is recorded in the original pilot report. Timing is a single host run.
At 50 iterations the learned policy improves over fixed PCFR+ on two of five
boards, ties on one and loses on two. Only the paired board reaches the
0.001 target for the learned policy. There is no consistent advantage over
the fixed and training-free comparators. No native promotion is justified.
Full native PLO4 parity and time-to-target remain open.

## Matched DDCFR and DPCFR+ evaluation

The [matched report](results/plo4-matched-v1.json) compares frozen DDCFR,
frozen DPCFR+, CFR+, PCFR+, DCFR, HS-PCFR+ 15/30 and HS-DCFR 15/30 on
the same five restricted weighted river fixtures. Each player has eight
hands. All modes share the tree, alternating updates and independent exact
best-response oracle. The HS variants are training-free and explicitly
separate predictive and nonpredictive updates. DDCFR uses the pinned upstream
ES network with deterministic argmax actions and its chosen action duration;
DPCFR+ holds its selected gamma for ten iterations. No policy is trained on
these boards. Each first sample is replayed with quality checks.

```sh
git clone https://github.com/rpSebastian/DDCFR /tmp/DDCFR
git -C /tmp/DDCFR checkout 0e4de9b3015640b3abceb431a9ff45cb18bbcd75
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python3 -m unittest tests.test_plo4_matched_schedules tests.test_dpcfr_plo4_transfer -v
python3 -m research.learned_schedules.plo4_matched --hands 8 --horizon 100 \
  --repeats 3 --ddcfr-upstream /tmp/DDCFR --output /tmp/plo4-matched.json
```

Install the research dependencies from `requirements-dpcfr.txt` first. The
upstream model digest is checked by the restricted loader. The report records
the source and model digests, fixture identities, schedules, checkpoint curves,
three rotated timing samples, process peak RSS and model sizes. Target is
exploitability at most 0.5% of the pot, checked every ten iterations.
Time-to-target includes setup and initial BR. Model loading and training are
shown separately and included in the cost summaries where known. DPCFR+
uses the recorded pilot training cost, amortized over five boards. The upstream
DDCFR training cost is unavailable, so its training-inclusive costs are null.

At iteration 100 DPCFR+ beats fixed PCFR+ on two of five boards. DDCFR
beats fixed DCFR on four of five, but its median solver time to target is
longer on all five. All modes reach the target on this restricted set.
These results do not establish a repeatable net benefit. Keep both policies
experimental. Full native ranges, action trees and parity remain unverified.

