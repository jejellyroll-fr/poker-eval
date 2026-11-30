# Safe Subgame Boundary CFV Comparison

Issue #352. Domain API: `include/poker_eval/solver/pe_safe_boundary.h`;
implementation: `src/solver/domain/safe_boundary.c`.

The repository's existing CFR-D resolver is in the legacy engine API. This
small v3 domain primitive does not add a second resolver or call that engine
implementation. It gives callers a conservative comparison for opponent
counterfactual values at a declared subgame boundary.

## Interval rule

For each boundary information set, the caller supplies a blueprint CFV and a
resolved CFV, each with an absolute error bound. With tolerance `epsilon`, a
row is within the requested margin only when

```text
resolved_cfv + resolved_abs_error
    <= blueprint_cfv - blueprint_abs_error + epsilon.
```

All rows must pass for `PE_SAFE_BOUNDARY_WITHIN_MARGIN`. If the lower bound on
the resolved value exceeds the upper bound on the blueprint value by more
than the tolerance, the result is `PE_SAFE_BOUNDARY_VIOLATION`. If neither
condition can be established, the result is
`PE_SAFE_BOUNDARY_INCONCLUSIVE`; uncertainty never gets treated as a pass.

The entries must be strictly sorted by unique information-set key, and the
provided count must equal the caller's expected complete boundary count. A
caller must explicitly assert a finite two-player zero-sum scope with a
complete boundary and a common CFV normalization. The domain helper can
check count/order/numeric validity; it cannot independently establish that
the caller's boundary enumeration or scope assertion is true.

## Guarantee limits

Passing this numeric comparison does **not** by itself certify a whole-game
safe replacement. The paper's assumptions still need to hold: the boundary
must cover the relevant opponent information sets, values must use the
correct counterfactual reach and compatible normalization, and the resolved
strategy must be stitched into the original game with legal actions and
perfect recall preserved. Whole-game exploitability must be measured by an
independent full-game best response.

This helper is intended to make errors and uncertainty visible in later
resolver integration. It does not perform local solving, nested resolving,
offline decomposition, strategy stitching, or whole-game certification. The
paper-equivalent safety proof, adversarial boundary fixtures, independent
oracle comparisons, and resource benchmarks remain open work for #352.
