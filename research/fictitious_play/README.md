# Tabular fictitious-play reference

This optional research runner implements exact best-response fictitious play
for small, finite, two-player zero-sum sequential games. OpenSpiel supplies the
tree semantics and exact best-response computation. The runner enumerates
each player's full decision tree, checks perfect-recall sequence consistency,
and forms the empirical average from cumulative realization plans. It then
converts those plans to behavior strategies, conditioning action mass on the
player's own predecessor sequence. Zero-reach information sets receive a
uniform legal-action policy and are counted.

Two conventions are explicit: `alternating` lets player 1 see player 0's
just-updated empirical policy in each round; `simultaneous` computes both best
responses against the same pre-round average. The final policy is evaluated
with exact exploitability, not self-play win rate. This is intended for tiny
tractable games; work and memory grow with the enumerated tree.

## Run

```sh
research/fictitious_play/run.sh --iterations 500
research/fictitious_play/run.sh --game leduc_poker --iterations 100 \
  --convention simultaneous --max-nodes 200000
```

Without `--game`, the runner loads `kuhn_poker_v1`, the shared manifest also
used by the sequence-form and Deep CFR references. Its ID and SHA-256 are
recorded in the report. Other explicit OpenSpiel games remain supported and
are reported without the Kuhn fixture provenance.

The output is `/tmp/poker-eval-fictitious-play-results/report.json` by
default. It includes the algorithm convention, strategy policy keyed by
information state, exact exploitability, number of exact best-response calls,
and elapsed time. The pinned OpenSpiel/SciPy runtime is optional and has no
dependency on the production C build or hexagonal solver ports.

This is the tabular baseline slice of #353. It does not implement neural FSP,
NFSP, or Single Deep CFR and does not claim scalability or PLO support.
