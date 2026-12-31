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

The `--combo-legality` test validates locks against the live PLO4 public
cards at write time and during traversal. A blocked private hand has no
legal betting action. Its action-0 storage slot is an inert placeholder,
and positive mass on action 1 is rejected. The test checks that a rejected
write preserves prior history, that a raw invalid stored lock fails traversal,
and that the corrected lock can be traversed. It runs in the RAM full-vector
lane.

The `--river-raise-smoke` test adds one full pot raise on the river when
the effective stacks permit it. The response is fold or call. It traverses
the full public-card support from the flop for one native iteration, checks
that unlocked raise regrets are emitted, and verifies that a three-action
river lock rejects mass on a blocked hand and emits no locked regrets.
This is a traversal smoke test, with no convergence claim. It excludes
raises on earlier streets, short all-ins and further raises.

The `--all-street-raise-smoke` mode enables one full pot raise per street
when effective stacks permit. Matched all-ins run out the remaining public
cards without further decisions. The test checks raise updates on all three
streets and the locked river policy during a full native flop iteration.
Short all-in raises and further raises remain outside this abstraction.

## Native bounded-raise A/B/C

Use the same full public support and weighted ranges with one full pot raise
per street when effective stacks permit. A is unrestricted. B fixes OOP on
the target river after five checks and a pot bet on turn 2d. For live hands,
the raise probability is 0.1, the fold probability is the original fold
weight minus 0.1, and the call probability is the remainder. Blocked hands
use the inert action-0 placeholder. C is a legal OOP response to B's frozen
IP policy, independently replayed and checked against the native response.

```sh
./build/tests/test_plo4_weighted_native_full --solve-raises A 4000 500 > A.log
./build/tests/test_plo4_weighted_native_full --solve-raises B 4000 500 > B.log
python3 tests/plo4_weighted_raised_compare.py A.log B.log
```

Exit 0 requires both admissible gains at or below 0.05 BB at a measurement.
Exit 2 means the iteration budget was exhausted or the comparison found an
out-of-tolerance residual. Exit 1 indicates an invocation or evaluation
failure. The report includes the unrestricted OOP gain, target reach, range
drift and street-level values and action frequencies. Street action values
are averaged over all visits to the player's street, with absent third actions
contributing zero. The fixture digest includes the bounded raise rules and
the three-action lock. Further raises and short all-in raises are excluded.

This path does not certify other backends, unrestricted raise rights, periodic relocking
or aggregate constraints.

## Recorded convergence run

The [A and B logs and comparison](fixtures/plo4_weighted_native_full/) record
a Release native run with measurement at iteration 2,500. Both invocations
exited 0. Reproduce the comparison with

```sh
python3 tests/plo4_weighted_full_compare.py \
  tests/fixtures/plo4_weighted_native_full/A.log \
  tests/fixtures/plo4_weighted_native_full/B.log
```

A and B can be regenerated with `--solve A 2500 2500` and
`--solve B 2500 2500`. The two unilateral gains are 0.04099 / 0.03878 BB
for A and 0.04049 / 0.03864 BB for B under the lock. B's unrestricted
OOP gain is 0.04293 BB. C's legal best response to B's frozen IP policy
has value 1.79217 BB. The B minus A root value is -0.00091645 BB.
The target path probabilities are 0.00005713 for A and 0.00035629 for B.
The logs retain street-level values, action frequencies and target ranges.

These residuals apply to the specified restricted betting tree and per-combo
lock. They do not certify raise rights, other backends or aggregate locks.

## Recorded bounded-raise convergence

The [A and B logs and comparison](fixtures/plo4_weighted_native_raised/)
record a native Release run. Both solves exited 0 at iteration 2,000.
The fixture marker was prepended to these logs after capture. The measured
executable predates the marker and uses the same solve and replay code.
The fixture SHA-256 is
`dd9e0ac8df92f1cb5294ba7ac7fc413a438503a98b4c864232ecc3d5bf6be086`.
The admissible unilateral gains are 0.04472 / 0.04911 BB for A and
0.04457 / 0.04853 BB for B. B's unrestricted OOP gain is 0.10442 BB.
Root EV is 1.83695 BB for A and 1.82974 BB for B, a difference of
-0.00721949 BB. C's legal response to the frozen IP policy is worth
1.93416 BB. Target reach is 0.00046984 in A and 0.00155926 in B.
The target range total variation between A and B is 0.35780 / 0.20720
for OOP / IP. The logs include street values and action frequencies.

To regenerate the recorded measurements, use `--solve-raises A 2000 500`
and `--solve-raises B 2000 500`. To verify the stored comparison run

```sh
python3 tests/plo4_weighted_raised_compare.py \
  tests/fixtures/plo4_weighted_native_raised/A.log \
  tests/fixtures/plo4_weighted_native_raised/B.log
```

The residuals certify only the bounded raise tree and specified per-combo
lock. They do not certify short all-in raises or additional raises.

The recorded-evidence test regenerates both comparison files from their
logs, checks the fixture identities and measured iterations, and rejects an
unknown fixture marker. Run it with
`ctest --test-dir BUILD_DIR -R '^test_plo4_weighted_recorded_evidence$' --output-on-failure`.
