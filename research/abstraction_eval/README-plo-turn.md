# PLO4 turn and river abstraction quality

This experiment extends the fixed-river measurements with a bounded two-street
fixture. It uses two weighted private hands per player, four candidate turn
cards and four candidate river cards. Card removal leaves 16 ordered legal
deals. The pot starts at 10 BB with 5 BB contributed by each player. Both
streets allow checking and one pot-sized bet, followed by a fold or call.
There are no raises or rake. Player 0 acts first on both streets.

The identity policy retains private hand identity. The card abstraction merges
the two private hands for each player. The action abstraction removes the
first player’s opening turn bet. The combined mode applies both restrictions.
Public cards and betting history remain visible in every mode.

Full-tree CFR produces reach-weighted average policies. Evaluation lifts each
policy into the original fixture and computes each player’s best response using
only that player’s private hand and public observations. NashConv is the sum
of the two unilateral gains in BB. The response may use the removed bet.
Zero-own-reach rows are explicitly assigned equal action probabilities, subject
to the opening-bet restriction. Missing policy rows raise an error during replay.

Run from the repository root

```sh
python3 -m unittest research.abstraction_eval.test_plo_turn_quality
python3 -m research.abstraction_eval.plo_turn_quality --checkpoints 10 100 500
```

The checked-in JSON records this command’s checkpoints, fixture fingerprint,
policy sizes, elapsed time and first observed crossings of fixed targets.
Elapsed time includes earlier checkpoint evaluations. A null crossing means
the target was not observed at the sampled checkpoints.

At 500 iterations, identity and card modes both report 0.06 BB NashConv.
Action and combined modes both report 12.5 BB. These results characterize
this restricted fixture only. They do not establish full-deck PLO quality or
runtime improvements. The tests compare showdown values with the independent
blocked oracle and a best response with pure-policy enumeration.
