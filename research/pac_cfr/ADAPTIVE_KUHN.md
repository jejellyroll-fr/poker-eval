# Per-infoset precision on Kuhn

`adaptive_kuhn` is an exact-arithmetic research harness for unweighted
vanilla CFR. Each infoset starts with signed fixed16 regrets at a declared
scale. After an update it tests the actual rounding error against a per-step
L1 budget, promoting to binary32 or binary64 when necessary. Tiers never
demote. The next update uses the stored values, including their prior errors.
An unsatisfied budget fails the run. The harness does not change native
solver defaults or certify other CFR variants.

For a fixed infoset, let the exact centered action update be `d_t`, the
stored regret be `S_t`, and the storage error be `e_t`, so that
`S_t = S_(t-1) + d_t + e_t`. The policy is regret matching on `S_(t-1)`.
The positive-part potential satisfies
`||S_t^+||_2 <= sqrt(||S_(t-1)^+||_2^2 + ||d_t||_2^2) + ||e_t||_2`
because the centered update has zero inner product with the positive
regrets and positive-part projection is nonexpansive. Iteration gives
`||S_T^+||_2 <= sqrt(sum_t ||d_t||_2^2) + sum_t ||e_t||_2`.
True cumulative regret differs from `S_T` by `sum_t e_t`, so its largest
positive coordinate is bounded by the preceding expression plus
`sum_t ||e_t||_infinity`. The harness uses exact L1 errors as upper bounds
on L2 errors. It sums local bounds per player and checks the resulting
NashConv bound against independent pure-response enumeration of the
own-reach averaged policy. Counterfactual values are exact in this experiment.

```sh
python3 -m research.pac_cfr.adaptive_kuhn --rounds 10 --mode adaptive --measure
python3 -m research.pac_cfr.adaptive_kuhn --rounds 10 --mode f64 --measure
python3 -m research.pac_cfr.adaptive_kuhn --rounds 3 --step-budget 1/1000000000000
python3 -m research.pac_cfr.adaptive_kuhn --rounds 5 --block-budget 1/10000000
python3 -m unittest research.pac_cfr.test_adaptive_kuhn
```

The optional block budget limits the sum of L1 storage errors over all
updates of each infoset. A tier must satisfy both the step budget and the
remaining block budget. Promotion retains the accumulated error from earlier
updates. If no tier can meet both limits, the run fails. The report counts
promotions triggered by the cumulative budget.

At the default budget the ten-round run committed 16 fixed16 and 104 f32
blocks. Eleven blocks promoted and none needed f64. The final regret payload
model is 92 bytes versus 192 for f64. A modeled one-byte tier and eight-byte
error accumulator per block add 108 bytes, bringing the adaptive total to
200 bytes. Alignment, average strategies and other allocations are excluded.
This example does not establish a memory saving after controller overhead.

`--measure` reports the Python harness wall time and process peak RSS,
including rational arithmetic and oracle work. These are not native solver
measurements. The harness runs on CPU and has no device transfers. The native
PLO4 matched-quality measurements are documented in `SAMPLED_STORAGE.md`.
