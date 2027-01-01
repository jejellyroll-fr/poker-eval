# PLO4 three-player flop comparison eligibility

This bounded control tests the comparison rules for #284 and #659. It
preserves the separate heads-up river campaign. It uses three weighted
two-hand ranges on Ks 9d 6d, four compatible joint deals and two ordered
runouts per deal. The full joint prior is the normalized product of hand
weights after removing collisions. The listed legal runouts are uniform
conditional on the joint deal.

Each player contributes 1 BB initially and has 3 BB behind. On the flop a
player may check or bet the 3 BB pot. The other players may fold or call.
There are no raises, no rake and no further decisions after the flop.
Showdowns use exactly two hole cards and three board cards. Utilities are
net BB including the initial contribution, with ties split equally.

The evaluator recomputes policy values and each seat's best response over
the same frozen complete policy. A response chooses one action per private
hand and public history, without seeing the other hands or future cards.
The quality metric is the sum of the three unilateral gains in BB. No
two-player Nash or division-by-two guarantee applies.

Run the control and tests from the repository root

```sh
python3 -m benchmarks.solver.plo4_multiway_flop_eligibility
python3 -m unittest benchmarks.solver.test_plo4_multiway_flop_eligibility
```

The [recorded control](fixtures/plo4_multiway_flop_eligibility_v1.json)
contains three seeded synthetic traces per method. Its seconds are
synthetic. The volatile trace changes policy more and finishes with a lower
residual than the steady trace. The steady trace never reaches the declared
3 BB control target. The partial local-EV trace is ineligible. The report
separately measures evaluator time and process peak RSS where available.
These figures do not rank actual solvers.

For replay, pass `--input FILE` with a
`pe-plo4-multiway-flop-traces/v1` document containing a timing source,
environment, positive `target_nash_conv_bb` and traces. Each trace declares
method, seed, game digest, evidence and checkpoints. A complete checkpoint
contains seconds and policy rows with seat, hand index, ordered public
history and first-action probability as a rational string. The second
action receives the remaining mass. `encode_policy` produces these rows.
The evaluator rejects missing, duplicate or invalid policy rows and
mismatched game identities. Time-to-target uses the first observed
checkpoint and its preceding checkpoint. It does not interpolate.
Incomplete evidence cannot produce a target time. Fewer than three
eligible seeds are flagged in the summary.
Aggregate crossing times are reported only when every supplied seed is
eligible and reaches the target, with at least three seeds. Otherwise the
summary records the reason and the number of observed crossings. Individual
brackets remain available for censored and incomplete campaigns.

The evaluator is exact for this restricted game. Supplied wall times and
environment descriptions are caller-reported. A full PLO4 flop solver or
commercial export requires separate mapping and independent verification
before its results can be compared.
