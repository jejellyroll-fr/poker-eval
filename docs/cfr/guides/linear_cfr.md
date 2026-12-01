# Linear CFR reference lane

The `lcfr` preset implements the iteration weighting from Linear CFR (Brown &
Sandholm, [Solving Imperfect-Information Games via Discounted Regret
Minimization](https://arxiv.org/abs/1809.04040)). At iteration `t`, the
counterfactual regret increment is weighted before it enters cumulative
regret:

```text
R_t(a) = R_(t-1)(a) + t * r_t(a)
```

The average strategy uses the same iteration weight, accumulating
`t * reach_t * strategy_t(a)` for each action. Thus linear averaging by itself
is not treated as LCFR.

The preset expands to full-vector traversal, regret matching, linear regret
weighting and linear strategy averaging. The validated reference lane uses
F64 and the `cpu_ref` update adapter. Other traversals and update adapters are
rejected until they implement the same weighting semantics. LCFR is opt-in;
it does not change the default solver configuration.

A two-iteration production-API fixture checks the weighted regret trajectory
and normalized average strategy against hand-computed values. The preset has
not yet been certified against the independent sequence-form LP and
best-response oracles tracked by issues #344 and #345, so benchmarks should
identify it as experimental until that comparison is complete.
