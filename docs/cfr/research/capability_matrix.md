# Solver capability and validation matrix

`solver_capability_matrix.json` is generated from the preset table in
`src/solver/domain/registry.c`. It records the exact registered algorithm tuple
for every preset and joins it with the validation status in
`solver_capability_metadata.json`. A preset being registered or covered by
expansion tests does **not** mean its convergence quality has been independently
validated.

Each preset row also names its execution lane and traversal mode. The execution
axis inventory lists the actual precision, storage-policy, and compute-backend
enum values from their public headers/name functions. Each value remains
linked to the resolver cross-product in `solver_resolver_matrix.json`.

Build the `pe-solver-matrix` diagnostic tool and emit the resolver results:

```sh
cmake -S . -B build -DBUILD_TESTS=OFF -DBUILD_EXAMPLES=OFF -DBUILD_BINDINGS=OFF
cmake --build build --target pe-solver-matrix
./build/tools/pe-solver-matrix --output docs/cfr/research/solver_resolver_matrix.json
```

The resolver matrix uses `PE_CAP_ALL` to isolate logical configuration
compatibility from host hardware detection. It records a compact status string
for the full precision × storage × traversal-backend × update-backend ×
terminal-backend × deterministic × pruning cross-product for each registered
preset, plus HS-DCFR15/30 custom schedule variants. Its axes and ordering are
included in the JSON so each status can be decoded exactly. Runtime backend
availability remains a separate question.

The generator also captures the special HS-PCFR+ schedule assignment and the
DCFR schedule enums/name mapping. HS-DCFR15/30 appear as custom-axis variants
with their required nonzero horizon, rather than being confused with named
presets or silently treated as fixed DCFR.

Regenerate or check the artifact from the repository root:

```sh
python3 scripts/research/generate_solver_capability_matrix.py
python3 scripts/research/generate_solver_capability_matrix.py --check
```

The matrix distinguishes resolver compatibility from oracle availability and
algorithm status. It calls out missing differential, mutation, poker-range,
paired-seed, and checkpoint-resume evidence. The sequence-form, Deep CFR,
fictitious-play, and Mirror-Prox research runners are listed separately from
production registry presets. The optional sequence-form EGT reference is also
listed separately; its generic Euclidean prox is bounded to small games and
does not implement the faster dilated-entropy treeplex prox.

Invalid axis combinations must be rejected by the plan resolver. An AUTO
backend resolution is reported as a fallback; it is not a license to silently
substitute one algorithm for another. See the resolver in
`src/solver/domain/plan.c` and rejection coverage in `tests/test_pe_registry.c`.

This is the initial auditable inventory for #345, not full acceptance: the
optional Deep CFR, fictitious-play, sequence-form LP, and Mirror-Prox runners
share the provenance-pinned Kuhn manifest in `research/fixtures/`, while
production methods have only limited one-step differential coverage and still
lack weighted NLHE/PLO fixtures. Runtime hardware availability remains outside
this logical resolver matrix under `PE_CAP_ALL`; the matrix is not a parity or
quality certificate. The optional #346 evaluator requires a complete explicit
information-set/action mapping and reports original-game NashConv beside the
abstract game's value; the difference is a diagnostic, not a rigorous bound.
The optional #347 strategy bundle importer adds exact game-tree and row-stream
hashing for neutral OpenSpiel exports; Monker-to-original-game certification
is still unsupported until that adapter is complete.

The production-oracle entries in `solver_capability_matrix.json` identify the
targeted `test_pe_solver_api` fixtures for vanilla CFR/CFR+, fixed and HS-DCFR15,
and exact weighted chance. Each entry records its tiny game's parameters,
hand-calculated expected regrets, and reference provenance. This is partial
trajectory coverage; it does not mark other algorithms, poker-range games,
convergence quality, or mutation testing as validated.

The external-sampling lane now checks each sampled update against the exact
action returns and current target policy in a tiny two-player fixture. The
opponent's sampled responses preserve the branch payoff, isolating the
counterfactual regret equation; this is one-step evidence, not convergence
coverage.

Fixed-horizon PLO4 lane-A campaigns now compare each available method against
CFR using the same range seed, then report per-seed exploitability deltas and a
two-sided 95% Student-t interval over the paired deltas. The interval is only
emitted with at least two compatible seed pairs; missing, duplicate, or
different-horizon inputs are exposed instead of treated as independent samples.
This is partial paired-seed evidence for the declared PLO4 river spots and exact
best-response evaluator, not coverage of every game or stochastic solver lane.
The checked-in [K9 pilot](paired_seed_pilot_k9.json) uses four seeds, 64 sampled
combos per range, and a 20-iteration horizon; it validates report generation,
not solver convergence or production-strength quality claims. Its PLO4 lane
declares each registered full-tree preset directly (including CFR-vector,
LCFR, ECFR, PCFR+, HS-PCFR+15/30, PDCFR+, WOP-CFR and VAD-CFR); external and
outcome-sampling presets are listed as unavailable in this deterministic
full-vector lane. The 20-iteration pilot had 13 methods complete all four seeds;
CFR+-chance was unsupported on this river spot and VAD-CFR had no average policy
to measure before its 500-iteration warm-up. The 1,000-iteration campaign's
preflight now runs through that warm-up, then records exact best-response
measurements without treating them as one-step oracle fixtures or convergence
certificates. In that campaign, 14 methods completed all four seeds;
CFR+-chance is unsupported on K9. VAD-CFR completed but regressed against CFR at
the measured 1,000-iteration horizon. CFR,
CFR-vector and ECFR are also listed as an identical-output group, so the pilot
does not claim that their measured policies differ on this spot.

The [K9 1,000-iteration campaign](plo4_cross_algorithm_k9_1000.json) extends
that fixed-horizon comparison to exact best-response checkpoints every 100
iterations with the same four seeds and 64 sampled combos. Fourteen methods
completed all seeds, leaving only CFR+-chance unsupported on this spot.
VAD-CFR's median exploitability was
57.060 mbb/game versus CFR's 30.480 mbb/game, a bounded empirical regression.
The report includes paired-seed confidence intervals and resource measurements,
but it remains one river spot and is not a general convergence certificate.

The outcome-sampling lane now also has a seeded one-step expectation check with
an asymmetric target policy. It compares the estimated regrets with direct
counterfactual values and catches the previous action-indexed baseline error;
this isolates estimator correctness and does not claim convergence coverage.

Run the source mutation campaign with:

```sh
python3 scripts/research/test_solver_oracle_mutations.py --jobs 4
```

The campaign creates an isolated temporary worktree, verifies the baseline
solver API and independent best-response tests, and then injects four source
mutations: doubled regret updates, uniformized chance weights, negated terminal
payoffs, and reversed best-response action mapping. Each mutation must fail its
analytical oracle; after restoring each source file, its targeted test must pass
again. The campaign reports a failure if a mutation survives or restoration
does not return to baseline. It covers these selected regret, chance, payoff,
and action-mapping paths, not every production solver lane.
