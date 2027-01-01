# Studio runtime memory limit

The Solver Setup field **Runtime RAM limit** accepts `auto`, an integer
number of MiB, or `0`. The default `auto` leaves the choice to
`pe-preflop-solve`. An explicit value is passed as `--max-ram`. Zero
disables the runtime guard. The driver reports its effective limit and stops
at an iteration boundary when the guard is reached.

The limit applies to the driver's accounted memory. It is not a hard cap on
process RSS or a guarantee against operating-system allocation failures.
The bounded river fixture preview describes its synthetic tree only. Imported
sampled solves have unknown state-space growth and cannot use that preview
as a prediction of their memory use.

Resuming a saved Studio run reuses the saved command and its limit. Start a
fresh solve to apply a changed limit. The CLI rejects MiB values that would
overflow the byte count for either `--max-ram` or `--desc-limit`.
