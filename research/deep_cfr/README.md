# Deep CFR reference runner

This optional CPU research adapter runs Deep CFR with the Apache-2.0
OpenSpiel v1.2 PyTorch reference. It is isolated under `research/`; it adds no
Python, PyTorch, or OpenSpiel dependency to the C library or its hexagonal
solver ports. The runner reports exact OpenSpiel best-response exploitability
for supported two-player sequential zero-sum games and exports the final
information-state policy.

## Run

With Docker available:

```sh
research/deep_cfr/run.sh --iterations 100 --traversals 10
```

Without `--game`, the runner loads the shared `kuhn_poker_v1` manifest and
records its SHA-256 in `report.json`. An explicit other game is reported
without canonical-fixture provenance. If `--fixture` is supplied, its game
must match any explicit `--game` value.

The output directory defaults to `/tmp/poker-eval-deep-cfr-results` and can be
changed with `DEEP_CFR_OUTPUT_DIR`. `report.json` records the seed, model and
traversal settings, training and exact best-response wall time, peak resident
memory, replay-buffer occupancy, loss values, and exploitability. `policy.json`
contains legal action probabilities keyed only by player and information state.
The runner renormalizes the reference policy over each state's legal actions
and uses that same normalized behavior policy for exploitability and export.

`--iterations`, `--traversals`, `--train-steps`, `--memory-capacity`,
`--hidden-size`, `--learning-rate`, and `--seed` are configurable. Training
costs for dependency installation and hardware are separate from the measured
training run. The pinned Python 3.8 image targets Linux amd64 for the legacy
OpenSpiel and PyTorch wheels.

## Scope

This is a baseline reference, not the VR-DeepDCFR+ / VR-DeepPDCFR+ algorithm
from #343. Those variants still require a clean-room specification and
independent reproduction. The runner intentionally rejects multiplayer,
simultaneous, and non-zero-sum games; it does not claim global convergence or
PLO performance. No trained weights are distributed: each invocation trains
from its configured seed. OpenSpiel's source is obtained through the
`open-spiel==1.2` package under its Apache-2.0 license; no upstream source is
copied into this repository.

## Bounded PLO4 pilot

`reproduce_plo4.py` trains the OpenSpiel Deep CFR baseline on the weighted
PLO4 one-street oracle game. The tensor adapter encodes the acting player's
private cards, ordered public board, player identity and betting history.
Opponent cards and the unrevealed turn river are excluded. Tests compare
tensors with information-state strings across all reachable histories.
The checkpoint contains the average policy network only and cannot resume
training. Each run checks the restored export against the original and compares
exact best responses with the independent sequence-form LP.

```sh
f=research/sequence_form/fixtures/weighted_plo4_showdown_v1.json
for street in turn river; do
  for seed in 1 2 3; do
    python research/deep_cfr/reproduce_plo4.py --fixture "$f" --street "$street" \
      --iterations 30 --traversals 20 --train-steps 3 --batch-size 8 \
      --hidden-size 32 --seed "$seed" --output "/tmp/plo4-$street-$seed"
  done
done
python -m unittest research.sequence_form.test_plo_neural_game research.deep_cfr.test_plo4
```

The [local snapshot](results/plo4-bounded-v1.json) records training, forward,
export, best-response and verification times, memory, samples, checkpoint
size and hashes. Mean exploitability was 0.342470 ± 0.008584 on turn and
0.337052 ± 0.007970 on river, using sample standard deviation over three seeds.
All six exports matched the independent LP within 1e-6. This is a tiny
synthetic check/bet/fold/call tree with fixed bet units, and does not establish
performance on full PLO4 betting trees. **No-go for production integration.**
