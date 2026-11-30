# Solver capability and validation matrix

`solver_capability_matrix.json` is generated from the preset table in
`src/solver/domain/registry.c`. It records the exact registered algorithm tuple
for every preset and joins it with the validation status in
`solver_capability_metadata.json`. A preset being registered or covered by
expansion tests does **not** mean its convergence quality has been independently
validated.

Each preset row also names its execution lane and traversal mode. The execution
axis inventory lists the actual precision, storage-policy, and compute-backend
enum values from their public headers/name functions. Each value remains
marked `not_enumerated` for combinations until the resolver cross-product is
generated and recorded.

The generator also captures the special HS-PCFR+ schedule assignment and the
DCFR schedule enums/name mapping. HS-DCFR15/30 appear as custom-axis variants
with their required nonzero horizon, rather than being confused with named
presets or silently treated as fixed DCFR.

Regenerate or check the artifact from the repository root:

```sh
python3 scripts/research/generate_solver_capability_matrix.py
python3 scripts/research/generate_solver_capability_matrix.py --check
```

The current matrix explicitly marks the precision × storage × stage-backend ×
determinism × pruning cross-product as not enumerated. It also distinguishes
oracle availability from algorithm status and calls out missing differential,
mutation, poker-range, paired-seed, and checkpoint-resume evidence. The
sequence-form, Deep CFR, fictitious-play, and Mirror-Prox research runners are
listed separately from production registry presets.

Invalid axis combinations must be rejected by the plan resolver. An AUTO
backend resolution is reported as a fallback; it is not a license to silently
substitute one algorithm for another. See the resolver in
`src/solver/domain/plan.c` and rejection coverage in `tests/test_pe_registry.c`.

This is the initial auditable inventory for #345, not full acceptance: it does
not yet enumerate valid execution-stage combinations or attach canonical
fixtures to every algorithm.
