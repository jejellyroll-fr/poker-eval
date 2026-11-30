# Adaptive precision policy prototype

Issue #355, CPU storage prototype. The solver-domain API in
`pe_adaptive_precision.h` evaluates one infoset/value-array block laid out as
`[action][combo]`. The RAM storage adapter compares scaled int16 and F32
encodings against F64, stores each block in its selected representation, and
commits the policy state only after encoding succeeds. The execution
configuration carries an explicit positive `precision_error_budget`; the
default remains F64. Storage ports advertise supported precision modes, and
the solver refuses adaptive mode when an injected adapter does not advertise
and implement configured creation.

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

The tracked bound covers the storage encoding contribution for one block; it
does not bound the downstream regret trajectory or strategy quality. GPU use
is rejected. The current checkpoint format stores decoded values but omits
adaptive tier and error-controller state, so save and resume refuse adaptive
configurations rather than silently resetting that state. Versioned
controller-state persistence, an independent numerical oracle, thin-mass and
saturation fixtures, held-out solve/BR comparisons, matched-resource
measurements and a mathematical regret-trajectory bound remain open gates
before production use. No performance or equilibrium-quality claim is made.
