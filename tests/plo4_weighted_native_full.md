# Weighted PLO4 native full-chance solve

The opt-in mode of `test_plo4_weighted_native_full` trains CFR+ from the flop
using a fresh RAM store for each invocation. A is unrestricted. B fixes OOP's
fold probabilities to 0.8, 0.2, 0.6, 0.4 at the specified river history on
turn 2d. The opponent remains free to avoid the path. C is the unrestricted
OOP best-response value against B's frozen IP policy at every decision.

The fixture uses the four weighted hands per seat in
`research/node_lock_wave1/plo4.py`, flop Ks 9d 6d, a 10 BB pot with 5 BB
sunk per seat, 100 BB stacks and zero rake. It enumerates 12 compatible
private pairs and 19,680 legal ordered public deals. Actions are check or
a pot bet capped by effective stack, and fold or call facing a bet. Raises
are outside this fixture. The canonical specification digest is
`f515dccdd9261fbc497882927cf592e1de8f49c4d3791ee0872c151d5c82bf8e`.

Run from the repository root after building the test target, substituting
the path to the executable from your build directory.

```sh
./build/tests/test_plo4_weighted_native_full --solve A 4000 500 > A.log
./build/tests/test_plo4_weighted_native_full --solve B 4000 500 > B.log
python3 tests/plo4_weighted_full_compare.py A.log B.log
```

Exit 0 means both unilateral gains are at most 0.05 BB at a measurement.
Exit 2 means the iteration budget was exhausted or the comparison found
a residual above tolerance. Exit 1 indicates an invalid invocation or
measurement failure. Shell scripts using `set -e` should handle exit 2
explicitly. A finite budget does not guarantee convergence.

Each measurement independently replays the average policy and checks
root EV. Street rows show decision visit mass, conditional EV, action-0
frequency and the two action values in the acting player's units. Target
rows show path probability and conditional private-hand distributions.
The comparison reports their total variation between A and B and between
B and C. C is constructed by backward induction with one action per OOP
hand and public history, using IP's frozen B policy. Its root value is
checked against both forward replay and the native unrestricted response
value. The constrained gain measures admissible deviations. The
`--response-check` regression exercises a learned nonuniform IP policy.

The `--lifecycle` test clones the baseline, checks that a river-only solve
leaves the ancestor unchanged, resets history on locking, compares a clean
rerun with a fresh store, and checks checkpoint resume and cancellation.
It uses a unique temporary checkpoint and removes it on exit.

This path does not certify other backends, raise rights, periodic relocking
or aggregate constraints.
