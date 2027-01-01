# Single Deep CFR research baseline

This bounded reference uses OpenSpiel 1.2's external-sampling Deep CFR traversal and advantage-network training. It retains each player's post-update network and skips training the separate average-strategy network. The history is weighted by iteration number. At an information set, each network's contribution is also weighted by its own action-sequence reach. Chance and opponent reach are excluded from this weight. Unreachable information sets receive a uniform legal policy.

The exporter enumerates a small game tree, checks consistent own reach across histories in an information set and stops at `--max-nodes`. The resulting frozen behavior policy is evaluated with exact OpenSpiel best responses. The saved history is reloaded and its exported policy compared with the original. The history and enumeration costs grow with the number of iterations and tree size.

Run the pinned optional Linux amd64 environment with Docker.

```sh
sh research/sd_cfr/run.sh --iterations 50 --traversals 20 --train-steps 5 --seed 1
```

Set `SD_CFR_OUTPUT_DIR` to change the output directory. With the optional research dependencies installed, run `python -m unittest research.sd_cfr.test_reproduce` for the mixture and checkpoint tests. The default fixture is Kuhn poker. Explicit games must be two-player sequential zero-sum games with information-state tensors.

The method follows [Steinberger 2019](https://arxiv.org/abs/1901.07621), particularly the linear realization-weighted average in equation 5. The report records the post-update snapshot convention. The OpenSpiel traversal's regret-matching fallback selects the highest advantage when no advantage is positive. OpenSpiel is distributed under Apache-2.0.

This is a research baseline for #353. It does not establish convergence, held-out generalization or PLO performance. Checkpoint history contains network weights and needs the reported architecture to reconstruct the models.

## Weighted NLHE fixture

For `universal_poker`, build OpenSpiel 1.2 with ACPC using the local research
dependencies. The stock Docker image does not include this native build.

```sh
PYTHON_EXECUTABLE="$(command -v python3)" sh research/sequence_form/build_open_spiel_acpc.sh /tmp/open-spiel-acpc
PYTHONPATH=/tmp/open-spiel-acpc/python python3 research/sd_cfr/reproduce.py \
  --fixture research/sequence_form/fixtures/weighted_nlhe_river_v1.json \
  --iterations 3 --traversals 2 --train-steps 1 --batch-size 2 --hidden-size 16 \
  --output /tmp/sd-cfr-nlhe
```

Traversal and export cache positive chance outcomes by history. Exact evaluation
uses Python best responses over the positive-mass tree. The river smoke run
checks the checkpoint and export only. It does not measure held-out performance.

## Local Kuhn smoke comparison

On Apple M5 arm64 with OpenSpiel 1.2, PyTorch 2.7.1 and NumPy 1.26.4, the command above produced the following results. The pinned Docker runtime was not available for this local test.

| Seed | Exact exploitability | Training seconds | History bytes | Peak RSS bytes |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 0.296525 | 2.10 | 2210831 | 319881216 |
| 2 | 0.302966 | 2.02 | 2210831 | 311738368 |
| 3 | 0.341826 | 2.20 | 2210831 | 295174144 |

These short runs validate the path and expose history costs. Their budgets differ from the NFSP runs, so the values cannot establish a method ranking.
