# Certificate-driven CFR allocation prototype

## Independent Kuhn check

`tests/test_cd_cfr_kuhn_oracle.py` enumerates pure best responses with exact
rational arithmetic. It checks the uniform policy's 11/12 NashConv and a
zero-gap equilibrium, then supplies those bounds to the native scheduler.
It also verifies that stale and local evidence cannot pass a global target.
Best-snapshot records reject observations from another game. The test audits
the certificate interface and snapshot selection, without measuring solver speed.

Issue #356 adds a solver-domain scheduling primitive in
`pe_cd_cfr_scheduler.h`. It works on a batch associated with one frozen policy
snapshot, identified by game hash, strategy hash, and policy version. The
module has no game, storage, traversal, or compute-adapter dependencies.

Each candidate carries local certificate evidence and caller-provided
estimates of expected global-gap reduction and computational cost. Fresh local
evidence is used only to admit the candidate to heuristic solve scheduling;
the ranking score is

```text
predicted_gap_reduction / (predicted_cost + cost_epsilon)
```

This score is a scheduling heuristic, not a bound. Local deviation gains can
overlap and depend on upstream reach, so the API never adds them together or
labels them a global Nash certificate. Candidate evidence must match all
three frozen-snapshot fields. Missing, malformed, or stale evidence produces
`RECERTIFY` work, ranked ahead of solve work. A changed policy version or
strategy hash therefore invalidates the old batch's local evidence.

Within solve work, candidates below the minimum visit count receive a coverage
tier. Work that has waited for the configured maximum age follows, ordered by
age, then fresh candidates follow by heuristic priority with a stable key tie
break. This gives bounded starvation pressure when the caller services
successive batch prefixes and updates visit metadata; it is not a regret
guarantee.

The independent global-certificate path is deliberately separate. Only a
current global interval can update the best-certificate record or pass a
target. Statistical intervals must be marked simultaneous-valid and retain
their confidence label; deterministic intervals remain distinguishable.
The best record stores the snapshot identity and evidence, while the caller
must retain the corresponding frozen strategy data.

This is not yet wired into the main traversal loop. A caller must alternate
frozen-policy certification, certificate-aware batch scheduling, solve or
recertification work, and invalidation after strategy changes. The API does
not prove an update/averaging convergence statement and makes no runtime or
time-to-target claim. Required follow-up includes independent tiny-game
oracles, stale-bound adversarial cases, reproducible best-snapshot storage,
ablation studies, and end-to-end benchmarks including oracle cost.
