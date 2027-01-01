# PLO4/5/6 turn and river quality

This experiment extends the bounded turn fixture to PLO5 and PLO6 and adds a
weak private hand to make the value of card distinctions visible. Each seat
has two weighted hands. The turn and river use the candidate cards in the
specification, with private-card removal and conditional chance weights.
Each street permits a check and one pot bet with fold/call responses. There
are no raises or rake. The pot starts at 10 BB.

Run from the repository root

```sh
python3 -m unittest research.abstraction_eval.test_plo_turn_quality research.abstraction_eval.test_plo_multicard_turn
python3 -m research.abstraction_eval.plo_multicard_turn --checkpoints 10 100 500
```

The [recorded results](plo_multicard_turn_results.json) include identity,
card-only, action-only and combined policies. Full-tree CFR generates
reach-weighted behavioral strategies. A zero-own-reach row is assigned an
explicit uniform distribution over legal abstract actions. Missing rows raise
an error. The removed opening bet has zero probability in the lift, while
responses after that bet remain defined.

The response evaluator groups by private hand and public observations for
original-game BR, and by the abstract bucket for internal BR. The original
response can use every legal action. Neither response sees the opponent's
hand or future cards. NashConv is the sum of unilateral gains in BB. The
first observed target is reported at sampled checkpoints only. A null value
means the target was not observed. Comparisons at a target require both
policies to reach it.

At 500 iterations, the original NashConv for identity is approximately
0.236, 0.240 and 0.121 BB for PLO4/5/6. Card-only gives approximately
0.194, 0.195 and 0.251 BB. Action-only and combined exceed 8 BB in all
three fixtures despite smaller internal gaps. These observations apply to
the finite fixtures and do not certify full-deck play.

Preprocessing is timed separately. Checkpoint elapsed time includes prior
checkpoint evaluations and excludes the current evaluation. Peak RSS is
cumulative for the process and uses the platform's getrusage units. Timing
and RSS vary by machine. The tests compare showdown results against the
independent five-card oracle and check strict policy coverage.
