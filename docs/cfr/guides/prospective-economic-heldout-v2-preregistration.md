# Prospective economic held-out v2 preregistration

## Freeze boundary

This generation freezes an outcome-free PLO4 river protocol. It has not run a
solver, inspected candidate EVs, or selected any parameters from evaluation
outcomes. The v1 rejection is retained separately in
`prospective-economic-heldout-v1-audit.md`.

Reproduce the fixture and protocol preflight from the repository root with:

```sh
python3 research/strategy_generalization/generate_prospective_economic_v2.py
```

The generated fixture is
`research/strategy_generalization/fixtures/prospective-economic-heldout-v2.json`.
Its exact byte hash is bound in
`research/strategy_generalization/results/prospective-economic-protocol-v2.json`.
The protocol records 12 distinct board suit-isomorphism families: four each in
development, validation, and final test. Every split contains two positive
selector contexts and two explicit negative abstention controls. The 12 context
families are the descriptive uncertainty units; private-card combinations are
correlated observations within a context, not independent samples.

## Eligibility

The hero seat is frozen per context, with the other seat designated opponent.
The semantic scope is the unopened river root where check and a legal half-pot
bet are mapped. Each context freezes its board, both ordered weighted ranges,
pot, stack, contributions, first actor, seed, solver budget, and checkpoint
ancestry identity.

Preflight reports four distinct quantities:

1. Structural quads-or-better hero holdings.
2. Structurally eligible holdings with positive range weight.
3. Positive-weight eligible holdings with at least one compatible positive
   opponent holding.
4. Realized intervention coverage, marked `NOT_EXECUTED` until frozen policy
   evaluation measures positive policy-dependent reach and a changed action
   distribution.

Compatible joint mass sums hero-weight times opponent-weight across legal
disjoint private-hand pairs. It is normalized by total compatible joint mass.
Decimal arithmetic preserves very small positive mass. Every required split
must contain positive compatible coverage; negative controls may have zero
coverage and must abstain.

Range-family checks canonicalize hand order, card order, duplicate holdings,
and global weight scale. Board leakage checks use suit-isomorphism keys.

## Frozen policy and execution choices

The transfer donor is bound to the certified-transfer policy hash in the
historical fixed-opponent artifact and to that source artifact's byte hash.
The fallback is bound to the historical weighted made-category-argmax policy
hash. The protocol freezes the generation procedure and context-specific seed
and checkpoint ancestry before execution; context-specific native policy
artifacts do not exist yet and will be hashed when generated.

The registered comparison arms are native solver reference, constant legal
actions, strength-only, in-sample category argmax, full certified transfer,
historical A-only semantic hybrid, blocker-blind matched heuristic,
nuts-blocker-only, conditional blocker-aware, compact integer scorecard,
selective hybrid, and frozen mixed minimax. Unsupported arms must be marked
unsupported with a reason; they cannot be silently omitted from summaries.

Opponent families are explicitly constructed synthetic policies: solver,
passive check-call, overfold, underfold, and aggressive raise-sensitive. The
prior is uniform over distinct behavioral policy families. These models are
not observed population behavior. Development is the only split where any
registered mixture or candidate selection may occur. Validation and final-test
tuning budgets are zero; selected parameters must be frozen before those
outcomes are inspected.

## Development-only native reference run

On 2026-12-22, the frozen native lane-a solver was run for 100 iterations on
the four development contexts only. No validation or final-test solver run,
candidate comparison, EV selection, or mixture selection was performed. The
deterministic run record is
`research/strategy_generalization/results/prospective-economic-development-run-v2.json`;
its protocol SHA-256 is
`ccfb7f392ed533233a932cceacd266c08999a61ffce2ef280300889ee704dce5` and its
fixture SHA-256 is
`aca81cfeedf993c84d5579a0e22b055d74c63264cc82d2a3c7cb45d14313097f`.

All four native reports completed at iteration 100 with exact best-response
measurement. NashConv / exploitability in chips were: development-positive-1,
4.5107088060 / 2.2553544030; development-positive-2, 7.3530701087 /
3.6765350543; development-negative-1, 1.3549111207 / 0.6774555604; and
development-negative-2, 6.7968989939 / 3.3984494970. These nonzero gaps show
that the 100-iteration profiles are bounded solver references rather than
converged equilibrium certificates. They are not candidate economic outcomes
and do not answer the factorial hypotheses.

The runner is
`research/strategy_generalization/run_prospective_economic_v2_development.py`.
It accepts only the v2 protocol with the frozen fixture hash, refuses to
overwrite a prior generation, and filters solver invocations to development
contexts. Reproduce in a clean checkout after building `pe-plo4-lane-a` with:

```sh
python3 research/strategy_generalization/run_prospective_economic_v2_development.py
```

## Limits and gate

The 12-context rationale supports a bounded synthetic development/validation/
final-test workflow and positive/negative eligibility checks. It does not
support population inference or real-world profitability claims. Candidate
policies, independent EV results, blocker-conditioned responses, and realized
intervention coverage are still absent. The native reference pilot does not
validate the factorial design. The final split remains unopened until all
candidate generation and mixture-selection parameters are frozen.

## Note added after preregistration (2026-12-25)

This note changes no registered choice. The "solver" profiles named above are frozen outputs of the
native PLO4 river lane, not equilibria. Independent checks indicate that the lane mis-solves games
with non-unit range weights, and the donor contexts use such weights: certified NashConv on the
#555 campaign contexts ranges from 1.79 to 11.98 chips. Read "solver reference" and the "solver"
opponent family as those particular strategies. No equilibrium, GTO or solver-quality claim follows.
