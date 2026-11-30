# Delta Sweep: fixed-board Omaha reaches

Issue #354, first prototype tranche. `pe_showdown_delta_t` is a solver-domain
operator for one fixed board, ranges, hand strengths, dead-card mask, pot, and
four-, five-, or six-card high-only hands. The caller creates it from one
opponent reach vector, then replaces that vector through
`pe_showdown_delta_update()`.

The initial state and dense rebuilds call `pe_showdown_wide_mass()`. A sparse
update applies each signed reach difference to every compatible hero hand's
cached gross share and compatible mass. A configurable changed-combo fraction
selects between that `O(hero_count × changed_opponents)` path and a full sweep.
The default fraction is 1%; it is an initial crossover heuristic, not a
benchmark-derived default. The algorithm holds only per-range arrays and
reports their resident and transient byte counts.

`pe_showdown_delta_snapshot()` returns gross shares and compatible masses in
the same units as the sweep. Callers that need net utility can subtract their
investment times the returned mass. The reported absolute error bounds include
the wide sweep's documented residual tolerance and an accumulated IEEE-754
roundoff budget for the sparse updates. A full rebuild resets that budget.
Near-zero masses are clamped only when their negative residue fits inside the
reported mass bound; larger negative values fail closed.

The operator does not cache across board, range-membership, payoff, or chance
changes. Recreate it when any of those inputs changes. It is single-threaded,
opt-in, and not wired into a production CFR traversal. The remaining research
work is to compare update sequences against the independent pairwise oracle,
instrument real CFR+ / DCFR / HS30 reaches, measure the dense crossover and
RSS, and validate the error budget over adversarial cancellation and thin-mass
fixtures before describing the output as certified.
