# Predictive CFR+

The opt-in `pcfr+` preset implements Predictive Regret Matching+ (PCFR+) on
the portable F64 full-vector CPU reference lane. Its policy follows Farina,
Kroer and Sandholm (AAAI 2021). At infoset `I`, with cumulative clipped
regret `z`, previous instantaneous regret `m`, and the policy `x_prev` that
produced it, the next policy is

```text
theta[a] = max(0, z[a] + sum_b(m[b] * x_prev[b]) - m[a])
x[a]     = theta[a] / sum_b(theta[b])
```

When the positive mass is zero, the policy is uniform. The first iteration
starts with zero regret and prediction, so it is uniform. After each full
vector traversal, the CPU reference adapter stores `max(z + delta, 0)` and
the observed instantaneous regret `delta`; it also persists the policy used
for that iteration. The average strategy uses iteration-squared weights.

The solver uses the paper's alternating-update convention. It walks the full
tree once for each player and applies that player's regret, prediction, policy
and average updates before the next player's traversal. Thus the second pass
observes the first player's updated policy. The preset rejects other
traversals, pruning, precision modes, compute update adapters, and
caller-supplied strategy callbacks instead of silently using a different
algorithm. Prediction and previous-policy arrays are part of the storage
estimate and checkpointed as ordinary versioned solver state.

This implementation covers PCFR+ only. HS-PCFR+, the independent small-game
oracle comparison, and the matched PLO4 river benchmark campaign from issue
#339 remain follow-up work; this guide makes no performance or convergence
claim for this implementation.
