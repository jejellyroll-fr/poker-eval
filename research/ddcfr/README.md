# DDCFR small-game reproduction

This optional research harness replays the authors' published evolutionary-strategy policy against the pinned reference implementation. It stays outside `src/solver`: the policy was trained in a separate Python/RL stack, so importing it into the C solver before evaluating its provenance, determinism, costs, and PLO performance would cross the intended architecture boundary.

## Provenance

- Paper: [Dynamic Discounted Counterfactual Regret Minimization, ICLR 2024](https://proceedings.iclr.cc/paper_files/paper/2024/hash/a89331e2ecbbd9d9618bc94717a91155-Abstract-Conference.html).
- Reference implementation: [rpSebastian/DDCFR](https://github.com/rpSebastian/DDCFR), pinned to commit `0e4de9b3015640b3abceb431a9ff45cb18bbcd75` (2024-04-22).
- The upstream repository declares the [MIT License](https://github.com/rpSebastian/DDCFR/blob/0e4de9b3015640b3abceb431a9ff45cb18bbcd75/LICENSE).
- Published policy: `models/model.pkl`, SHA-256 `bf365b6f0be9d249b026f12778faab1f2114c9d6d6702e9c4bbf983f1636f93f`, 42,251 bytes.
- Runtime: Python 3.8.20, PyTorch 1.13.0, OpenSpiel 1.2, Gym 0.21, Stable-Baselines3 1.6.2. The Docker base image and Python dependency graph are pinned in this directory; the runner uses Linux amd64 so the legacy upstream wheels remain available.

The upstream requirements file names `pickle5==0.0.12`, which has no published release at that version and is not imported by the pinned inference path. The lock here omits that unused dependency. Gym 0.21's invalid optional `opencv-python>=3.` metadata prevents wheel creation with the pinned packaging tools, so pip 22 falls back to its legacy `setup.py install`; no source patch is applied.

## Run

From the repository root, with Docker available:

```sh
research/ddcfr/run.sh
```

This checks out the pinned source into a temporary directory, verifies the source, model, published baselines and game data, builds the isolated image, then writes CSV curves, a JSON cost report, and a JSON comparison against the author's checked-in curve and fixed DCFR under `/tmp/poker-eval-ddcfr-results`. Select games or iteration count (1 through 1,000, the coverage of the pinned comparison CSVs) with the runner's arguments. Shortened runs keep the upstream 1,000-iteration policy horizon, preserve the last policy coefficients, and truncate only that action's duration at the requested cutoff, so their policy inputs match the published curve prefix:

```sh
research/ddcfr/run.sh --games KuhnPoker LeducPoker GoofSpiel3 --iterations 1000
```

The policy sees the upstream observation (normalized iteration and normalized exploitability) and emits the upstream action (`alpha`, `beta`, `gamma`, and duration `tau`). By default, each game is evaluated for 1,000 CFR iterations with the upstream exact best-response measurement after each iteration. The JSON reports model load time, policy inference time/calls, model size, touched nodes, total game time, and peak process RSS. It does not include policy training cost because the pinned repository publishes the weights but no training run/checkpoint or cost record.

## First reproduction on Apple Silicon

The captured run used Docker Linux amd64 under emulation on Apple Silicon. Times are therefore host-specific; the exploitability values and step counts are the comparisons of interest.

| Game | DDCFR at 500 | DDCFR at 1,000 | Author CSV at 1,000 | Fixed DCFR at 1,000 | Inference calls / time | Peak RSS | Total game time |
|---|---:|---:|---:|---:|---:|---:|---:|
| Kuhn Poker | 1.69876e-4 | 4.02094e-5 | 4.02094e-5 | 1.46500e-4 | 603 / 0.089 s | 439 MB | 5.92 s |
| Leduc Poker | 6.24461e-4 | 1.32296e-4 | 1.19849e-4 | 1.52708e-4 | 602 / 0.200 s | 464 MB | 278.83 s |
| GoofSpiel-3 | 1e-12 | 1e-12 | 1e-12 | 3.49476e-9 | 504 / 0.085 s | 444 MB | 7.07 s |
| Small Matrix | 5.82806e-4 | 1.40747e-4 | 1.40747e-4 | 9.25599e-3 | 592 / 0.079 s | 446 MB | 4.90 s |

Four 1,000-iteration curves were generated and compared with the CSVs checked into the pinned author revision. The locally replayed curves match those CSVs closely on Kuhn, GoofSpiel-3, and Small Matrix (maximum absolute exploitability differences `4.7e-13`, `0`, and `1.3e-14`). Leduc's maximum absolute difference is `3.69e-3`; its final value is 10.4% above the checked-in value. Repeating the local harness produced byte-identical Kuhn and GoofSpiel-3 CSVs. The small Leduc discrepancy is not enough evidence to claim paper-level parity, and no repeated Leduc run with a separately built solver is included.

The measured policy inference is a small share of these exact-BR runs, but the model's 42 KB file is not the full deployment footprint. The pinned research image is about 2.1 GB, and the training cost is unknown. This is a reproduction aid, not a solver integration or a complete evaluation of #342.

## Integration decision

**No production integration yet.** The small-game replay shows a promising signal against the pinned fixed DCFR baseline, but does not establish a repeatable quality/time advantage on this project. In particular, it has not evaluated HS15/HS30, PCFR+/HS-PCFR+, or the same PLO4 river trees and independent BR metrics used by #284. The repository also lacks a training artifact, held-out policy provenance, checkpoint/resume evidence, and a measured training budget. Keep DDCFR/DPCFR+ experimental until those gates are satisfied; do not silently substitute a deterministic schedule or PDCFR+ for the learned policy.
