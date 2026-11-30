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
