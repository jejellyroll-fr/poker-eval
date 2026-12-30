# Native multi-size lock lifecycle

The restricted PLO4 fixture in `test_plo4_river_raise_native` also exercises
the lock lifecycle with the swapped ranges and half-pot/pot action tree.
Run the CTest target of the same name in a build with tests enabled.

The test first accumulates history, runs a river-only traversal and checks
that the saved flop average is unchanged. It then changes one river policy
through the checked reset API, restarts at iteration one from the flop and
compares every regret and average against a clean solve. A checkpoint is
loaded into a separate store and its next iteration is compared against both
controls.

A separate solver control requests a graceful stop during terminal traversal.
The completed iteration and stop reason are checked, and all regret and
average arrays are compared with a one-iteration solve. A stop request can
finish the current iteration before returning.

These are deterministic tests of the full-vector RAM path on restricted
runouts. They do not certify other backends, periodic relocking, aggregate
constraints or full-deck native traversal.
