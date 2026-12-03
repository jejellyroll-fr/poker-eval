# Strategy practice

The `poker-eval-trainer` command reads compact `.pe_sol` strategy snapshots.
Select a score with `--scoring-mode`:

- `frequency` records choices and reports total-variation distance between the
  observed action frequencies and the solved distribution for each revisited
  infoset. A single action is not an economic grade.
- `mix-practice` draws a reproducible target action from that distribution
  using `--seed`. Matching the draw measures practice behavior; it is not an
  EV grade.
- `economic` reports conditional-EV coverage. The current compact `.pe_sol`
  reader exposes action probabilities but no conditional action EV, so these
  rows are reported as unavailable. Frequency is never used to invent an EV
  loss.

The default drill mode remains `progressive`; `balanced` and `review` control
spot selection independently of the score mode. `--export-html` produces a
local frequency-practice page and therefore only accepts the default
`frequency` score mode.

Session reports use `pe-trainer-session/v2`. The legacy `answered`,
`best_answers` and `probability_loss` fields remain available for readers of
version 1 files; `best_answers` and `probability_loss` are explicitly legacy
highest-frequency metrics, not economic results. Version 2 adds per-context
frequency fidelity, sample coverage, EV availability and mix-practice counts.
New metrics cover the current invocation. A version 1 report can still be
passed to `--resume-session`.
