# NFSP research baseline

This optional runner trains OpenSpiel 1.2's PyTorch NFSP agents on a two-player sequential zero-sum game. Each agent samples its best-response or average-policy mode per episode. The DQN learns from replay and the average network learns from the best-response reservoir. A local DQN adapter uses a boolean legal-action mask for PyTorch's `masked_fill`.

Run the pinned Linux amd64 research environment with Docker.

```sh
sh research/nfsp/run.sh --episodes 10000 --seed 1
```

The output defaults to `/tmp/poker-eval-nfsp-results` and can be changed with `NFSP_OUTPUT_DIR`. The report records budgets, seed, fixture provenance, resource usage and exact OpenSpiel best-response exploitability of the exported average policy. The checkpoint contains network weights and is verified by restoring and comparing the frozen policy. Replay buffers and optimizer state are not saved, so training cannot be resumed from it.

For a local environment with the pinned research dependencies installed, run `python -m unittest research.nfsp.test_reproduce`. The test checks legal probabilities, checkpoint restoration and repeatability for a fixed seed. The fixture defaults to Kuhn poker. Use `--game leduc_poker` for an explicit alternate game. Policy export enumerates the tree and stops at `--max-nodes`.

The upstream method is described by [Heinrich and Silver](https://arxiv.org/abs/1603.01121). OpenSpiel is distributed under Apache-2.0. This baseline does not establish convergence or PLO performance. Single Deep CFR and held-out cost comparisons remain separate work under #353.

## Local Kuhn smoke comparison

On Apple M5 arm64, OpenSpiel 1.2, PyTorch 2.7.1 and NumPy 1.26.4, three CPU runs used 10,000 episodes each. These local runs used a newer PyTorch than the pinned Docker image. The Docker image still needs its own validation.

| Seed | Exact exploitability | Training seconds | Peak RSS bytes | Checkpoint bytes |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 0.141852 | 5.52 | 313212928 | 93396 |
| 2 | 0.137486 | 4.68 | 309526528 | 93396 |
| 3 | 0.128617 | 4.63 | 336101376 | 93396 |

Use the same command with `--seed 1`, `--seed 2` and `--seed 3` and separate output directories. These short runs establish the export and evaluation path. They do not demonstrate convergence.
