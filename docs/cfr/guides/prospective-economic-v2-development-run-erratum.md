# Erratum: runner identity of the v2 development run

Scope: `research/strategy_generalization/results/prospective-economic-development-run-v2.json`.
The artefact is frozen and is left unchanged.

## What is wrong

Its `runner_source_sha256` field was not recorded by the execution that produced
the run. The run was committed in `605e342f` without that field. The field was
added in `7d4f9edc` and replaced in `2a3edc65`, both times together with a change
to the runner and without re-running it. The recorded value therefore identifies
a later revision of
`run_prospective_economic_v2_development.py`, not the code that ran. Do not use
this field as execution provenance.

## Evidence of record

`prospective-economic-v2-reference-run-r1.json` supersedes the development run as
the v2 development solver reference. Its generation was frozen before execution,
and its `runner_source_sha256` matches the committed reference runner.

For the four development contexts, the tree manifests and frozen profiles of both
runs are byte-identical. The solver reports differ only in timing fields and
`peak_rss_bytes`. No validation or final-test context was executed by either run.

## Solver reference caveat

The solver profiles of both development runs are bounded outputs of the native lane, not equilibria.
Independent checks indicate that the lane mis-solves games with non-unit range weights; the cause is
not diagnosed or fixed. The matching profiles of the two runs show the runner identity is not the
only record of what ran; it does not make either profile a solution.
