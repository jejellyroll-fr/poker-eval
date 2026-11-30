# Counterexample-guided abstraction refinement prototype

Issue #359, first refinement tranche: `pe_cgar_refinement.h` consumes a frozen
set of hand action-value signatures from original-game best-response witnesses
and proposes one deterministic bucket split. It operates in the solver
domain; an evaluator/oracle supplies values and witness reach, while the
abstraction adapter remains responsible for persistence and lifting. The
proposal refuses evidence unless the witness snapshot's game hash, strategy
hash, and policy version match the caller's frozen expected snapshot.

For each pair of hands already in one bucket, the witness conflict is the
maximum absolute action-value difference over all supplied witnesses and
common legal actions. The selection priority is

```text
conflict * max(pair impact weights) / mean(bucket split cost)
```

This is a heuristic. Reach-weighted conflict is reported separately, and
zero/low hand or witness reach is flagged rather than silently treated as a
zero strategic conflict. The caller's impact weights can express an explicit
allocation choice; they are not certified reach corrections.

The selected bucket is divided by a deterministic two-medoid refinement
initialized from the selected conflicting pair. Ties use stable hand keys;
the seed with the lower key retains the parent bucket id and the other cluster
gets the appended id. The output mapping is versioned and hashed in key order,
independent of input row order. Caller-supplied hand and distance-evaluation
caps bound memory and work; failure to converge within the iteration limit
leaves outputs untouched.

The candidate scan is quadratic in hands per existing bucket and evaluates
each distance across witness/action coordinates. Medoid refinement adds
quadratic distance work per iteration. The explicit distance-evaluation cap
refuses workloads that exceed the caller's budget; it does not promise a
subquadratic regime.

This does not certify abstraction error, prove perfect recall, solve or lift a
strategy, retain best certified snapshots, or show monotone exploitability.
The witness metric can overfit the supplied witness set. Independent held-out
original-game BR evaluation, deterministic mapping serialization/lifting,
rollback integration, adversarial fixtures, and equal-memory/time benchmarks
remain required before using the split in a production abstraction.
