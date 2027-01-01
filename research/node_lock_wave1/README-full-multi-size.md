# Full public chance with half-pot and pot bets

The CFR+ reference supports half-pot and pot opening bets with
`--half-pot`. The experiment uses one legal pot raise per street,
two hands per seat, a 10 BB pot and 100 BB stacks behind. It enumerates
6,560 ordered deals from four disjoint private pairs. Every pair has
41 legal turns and 40 legal rivers per turn. The seats are swapped from
the default fixture. Further raises and other sizes are excluded.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -m research.node_lock_wave1.plo4_full_cfr \
  --full-deck --swap-seats --raises all --half-pot --iterations 1000 \
  --tolerance 0.02 --output-dir /tmp/plo4-multi-single
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -m research.node_lock_wave1.plo4_full_cfr \
  --full-deck --swap-seats --raises all --half-pot --lock-turn any \
  --iterations 2000 --tolerance 0.02 --output-dir /tmp/plo4-multi-any
```

Use fresh output directories. The [single-turn report](full_multi_size_single_turn.json)
and [any-turn report](full_multi_size_any_turn.json) contain the fixture
digests, street decisions, range drift and unilateral gains.

For the single-turn lock, A and B have root values of approximately
−4.99985 and −4.99978 BB. The difference is below the 0.02 BB gap
tolerance. For the any-turn lock, A and B are approximately −4.99985 and
−5.09280 BB, with gaps of 0.01737 and 0.01861 BB. B reaches the locked
decision with probability 0.1550. C is a best response to the B opponent
frozen at every decision. The two lock scopes define different games.

The restricted multi-size test compares CFR+ with the sequence-form LP
and its independent state-tree evaluator. The full-deck runs use finite
tree best responses in float64. They do not certify native full-deck
traversal or unrestricted pot-limit play.

The separate three-stage control for #789 runs through the native traversal
in `test_multistreet_lock_vector`. It checks 55% and 80% folds, conditional
river/turn/root values, ties, unchanged optima, unreachable and off-policy
locks, and payoff/propagation mutations. Run it with
`ctest --test-dir build -R '^test_multistreet_lock_vector$' --output-on-failure`.
