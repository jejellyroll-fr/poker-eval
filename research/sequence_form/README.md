# Sequence-form equilibrium reference

This optional, bounded oracle addresses the missing tree-to-sequence-form
reference in #344. It enumerates legal histories and chance probabilities
through OpenSpiel, checks perfect recall at every information set, builds both
players' realization-flow constraints and the payoff matrix independently of
the poker-eval traversal, then solves the two saddle LPs with SciPy HiGHS.
The resulting realization plans are converted to behavior policies; zero-reach
information sets use a uniform legal-action policy and are counted explicitly.
An independent OpenSpiel exact best response reports exploitability of the
converted profile.

The runner is deliberately outside `src/solver`, with Python dependencies
isolated in a pinned Docker image. Tree enumeration, sequence counts, payoff
cells, and the aggregate dense flow/LP constraint matrices have explicit
limits; the dense allocation estimate is checked before those arrays are
created. It rejects simultaneous, multiplayer, and non-zero-sum
games; it does not certify abstracted games or claim support for PLO ranges.
OpenSpiel and its game tree are a research dependency, not a mandatory build
dependency. The SciPy solver reports feasibility residuals and the two
independently optimized game values so a numerical disagreement remains
visible.

## Run

```sh
research/sequence_form/run.sh
research/sequence_form/run.sh --game leduc_poker --max-nodes 200000
```

With no game argument, the runner loads the shared `kuhn_poker_v1` manifest.
Reports include its SHA-256 and source when that fixture is active. An explicit
different `--game` loads that OpenSpiel game without claiming the Kuhn fixture;
`--game` and `--fixture` must identify the same game when used together.

By default, JSON is written to `/tmp/poker-eval-sequence-form-results/report.json`.
The `policy` array contains each player's realization-derived behavioral
policy. `duality_gap`, both flow residuals, LP inequality residuals, exact BR
exploitability, node/sequence counts, and zero-reach information-set counts
are included in the report. This is a bounded initial oracle; independent
weighted poker fixtures, corruption tests, rational cross-checks, and external
Gambit comparisons from #344 remain follow-up work.

## Mirror-Prox reference

`research/sequence_form/run_mirror_prox.sh` runs an F64 Euclidean Mirror-Prox
reference on the same realization-plan polytopes. It uses extragradient steps
with SLSQP Euclidean projections and reports the exact sequence-form saddle
gap, the independent best-response exploitability, and the #344 LP reference
value. The ergodic average is taken over extragradient midpoint realization
plans. A Frobenius-norm bound sets a conservative step size.

```sh
research/sequence_form/run_mirror_prox.sh --iterations 500
```

The no-argument game selection uses the same `kuhn_poker_v1` manifest as the
sequence-form LP, Deep CFR, and fictitious-play runners; the report records the
fixture ID and SHA-256.

This is a small-game research reference. SLSQP projection cost makes it
unsuitable for large poker trees. It is Euclidean Mirror-Prox over realization
plans, not the paper's treeplex-entropy EGT method; EGT and benchmark gates from
#350 remain unimplemented. No production default changes.
