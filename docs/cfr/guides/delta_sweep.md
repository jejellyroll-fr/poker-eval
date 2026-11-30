# Delta Sweep: fixed-board Omaha reaches

Issue #354, first prototype tranche. `pe_showdown_delta_t` is a solver-domain
operator for one fixed board, ranges, hand strengths, dead-card mask, pot, and
four-, five-, or six-card high-only hands. The caller creates it from one
opponent reach vector, then replaces that vector through
`pe_showdown_delta_update()`.

The initial state and dense rebuilds call `pe_showdown_wide_mass()`. A sparse
update scans the incoming reach once to collect changed opponent indices, then
applies each signed reach difference to every compatible hero hand's cached
gross share and compatible mass. Its work is
`O(opponent_count + hero_count × changed_opponents)`; it does not walk unchanged
opponents for every hero. A configurable changed-combo fraction selects
between that path and a full sweep. The default threshold estimates dense-sweep
sorting and subset work against the reach scan plus sparse pair visits, with a
0.5 safety factor. It is a cost-model heuristic, not a benchmark-derived
crossover. The algorithm holds per-range arrays and a temporary changed-index
list, and reports worst-case resident and transient byte counts.

`pe_showdown_delta_snapshot()` returns gross shares and compatible masses in
the same units as the sweep. Callers that need net utility can subtract their
investment times the returned mass. The reported absolute error bounds include
the wide sweep's documented residual tolerance and an accumulated IEEE-754
roundoff budget for the sparse updates. A full rebuild resets that budget.
Near-zero masses are clamped only when their negative residue fits inside the
reported mass bound; larger negative values fail closed.

The operator does not cache across board, range-membership, payoff, or chance
changes. Recreate it when any of those inputs changes. It is single-threaded,
opt-in, and is not wired into the production CFR traversal. The explicit
`pe_plo4_cert_evaluate_with_delta_sweep()` entry point can exercise it over the
fixed PLO4 river certificate tree. That path always returns
`not_certified` / `delta_approximation`; it is a tracing prototype, not a
certificate.

`test_pe_showdown_delta` is a direct O(H*O) pairwise oracle for 4-, 5-, and
6-card hands. It compares every hero's gross share and compatible mass after
creation, sparse signed updates, a dense rebuild, repeated updates, and a
rejected negative reach. Each observed difference must fit the state-reported
error bound; the fixtures include non-dyadic reaches, ties, dead cards, and
blockers. A thin-mass fixture also performs repeated updates with large reaches
on hands blocked by every hero while the compatible mass stays below `1e-9`.
This verifies small deterministic traces, not a general proof of the bound.
The remaining research work is to record real CFR+ / DCFR / HS30 reaches,
measure the dense crossover and RSS, and stress the error budget with stronger
adversarial cancellation before describing the output as certified.
