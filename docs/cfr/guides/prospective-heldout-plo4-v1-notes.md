# Prospective PLO4 river held-out v1: notes

These notes accompany the frozen v1 fixture, protocol and report. They do not change them.

## Supersession: context range corrected before any outcome

| | first freeze (superseded) | current freeze |
|---|---|---|
| fixture commit | `02ad58a8` | `0c2bc3fc` |
| fixture SHA-256 | `1ed20621398ec8c0df35420509f13b74da9e887e1a916fe743ad8a239853b55f` | `bb29b4b08e341d8a3cd7c0f2ee84efb4e08d8d042c67fcc0478fa60668117e4e` |
| protocol commit | `02ad58a8` | `31b20176` |
| protocol SHA-256 | `7c2a8c634b60a289cebc8e2b61e0405d58c64953fccb79e8dc850b5422e3cfd4` | `b7fb4e768a1d9b4b4ada61cbf6692e3305850ceefc486e2ed5bb67b97fe6a2ac` |

Reason: in context `plo4-prospective-heldout-a` (board `Ac8s6d4h2c`) the second range held
`AcAdKcQc`, which shares `Ac` with the board and is not a possible holding. It was replaced by
`AdAhKdKh` with the same weight. The first results were committed afterwards (`7082561d`). The
correction kept the version name, so it is recorded here. The repository cannot show whether a solve
was attempted on the first fixture.

## Solver reference caveat

The profiles called `target_solver`, "source solver" or "solver reference" for these contexts are
frozen outputs of the native PLO4 river lane, not equilibria. Their certified NashConv is 1.29 and
2.44 chips. Independent checks indicate that the lane mis-solves games with non-unit range weights,
which these contexts use; the cause is not diagnosed or fixed. Values measured against these profiles
are fixed-policy values against these particular strategies. They support no equilibrium, GTO or
solver-quality claim. The best-response and NashConv measurements of a given profile are unaffected.

## Reproduction commands

The commands quoted in `heldout-baseline-report-v1.md` start with `rtk`, a local output filter that
is not part of the repository. Run them without that prefix.
