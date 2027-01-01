# Note on the reports in this directory

The reports here are generator output and are left unchanged.

## Reference profile caveat

`target_solver`, and the opponent models built from it (`target_solver_seat*`,
`solver_passive_p_*`), are the frozen output of the native PLO4 river solver for
`plo4-solver-two-raise-1`. Its certified NashConv is 11.98 chips in a 52-chip
pot: it is not an equilibrium. The native certificates measure exact best
responses; their `guarantee: nash` and `converged` fields do not mean that this
profile converged. Comparisons with it describe that frozen profile only and
support no equilibrium, GTO or solver-quality claim.
