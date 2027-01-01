# Adaptive controller usage diagnostics

The RAM storage exposes `pe_storage_adaptive_usage`. Solver clients can use
`pe_solver_adaptive_usage` while the solver is alive. Both queries leave
pending decoded spans untouched. Other storage adapters return
NOT_IMPLEMENTED through the solver API.

The three commit counters count successful dirty-span commits by selected
tier. The fraction `f64_commits / (fixed16_commits + f32_commits +
f64_commits)` measures F64 selections when the denominator is nonzero.
`f64_fallbacks` counts transitions from a reduced tier to F64, excluding
initial F64 selections. These counters describe storage commits, which can
include commits caused by reads or checkpointing. They do not count solver
iterations or action-value operations. Counters saturate at UINT64_MAX.

`controller_bytes` is the allocated payload of the per-array controller
block tables, including unused capacity. It excludes allocator overhead,
pointer tables, staging spans and value arrays. Those remain included in the
normal storage memory report where applicable.

Diagnostics start at zero on storage creation and are not serialized.
Controller state and its error bound continue to use the existing checkpoint
format. A restored instance therefore starts a new diagnostic interval.
The native storage test covers a reduced-tier commit followed by a
near-tie F64 fallback.
