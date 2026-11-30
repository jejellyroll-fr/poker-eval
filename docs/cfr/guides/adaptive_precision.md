# Adaptive precision policy prototype

Issue #355, first policy tranche. The solver-domain API in
`pe_adaptive_precision.h` evaluates one infoset/value-array block laid out as
`[action][combo]`. It compares F16-style fixed-point and F32 encodings against
F64 and returns a planned tier. Storage adapters own encoding and persistence;
they call `pe_adaptive_precision_block_commit()` only after their block write
succeeds. The policy itself performs no I/O and does not alter solver defaults.

For a proposed encoding at update `t`, let `e_t` be the maximum absolute
per-value difference between the input block and its decoded representation,
plus a conservative floating-point allowance. The tracked storage bound is
`E_t = E_(t-1) + e_t`, rounded upward. This is a block-local L-infinity bound,
not an exploitability or equilibrium certificate. If each action value has
error at most `E_t`, the difference between two action values has error at most
`2 E_t`; the policy therefore keeps a reduced tier only when every combo's
best action is separated from its runner-up by more than that amount. Exact
ties and ambiguous orderings stay at F64.

Demotion uses a configurable hysteresis fraction of the block's fixed error
budget. Promotion is monotone with respect to the tracked bound: moving to F64
does not erase historical error. The plan/commit split lets a storage adapter
avoid advancing the policy state when persistence fails. Each plan carries its
source block version, so repeated or stale commits are rejected.

This tranche provides a domain policy primitive, not an integrated adaptive
storage representation. It has not been attached to the storage port or solver
execution plan, and it does not bound the downstream regret trajectory or
strategy quality. Those remain explicit gates before production use, along
with independent numerical fixtures, held-out solve/BR comparisons, memory
accounting and restart semantics. No performance claim is made.
