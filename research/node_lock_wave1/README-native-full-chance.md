# Native weighted PLO4 full-public-chance control

`test_plo4_weighted_native_full` runs one full-vector iteration with the
weighted private ranges in `plo4.py`. It enumerates the 49 public turn
candidates and 49 river candidates, excluding repeats and private blockers.
There are 12 compatible private pairs and 19,680 legal ordered deals.
The chance denominators are 41 and 40 conditional on the private pair.

The test compares each OOP hand's root action regret before and after a
per-hand river lock on turn 2d with a separately generated Python reference.
The reference uses the independent five-card evaluator and the same fixed
uniform policy outside the lock. The locked fold probabilities are 0.8, 0.2,
0.6 and 0.4. The test uses a 10 BB pot, 5 BB sunk per seat, 130 BB behind,
zero rake, and check/pot/fold/call actions. Pot bets are capped by the
effective stack. No raises or additional bet sizes are offered.

```sh
python3 tests/plo4_weighted_native_oracle.py --check tests/plo4_weighted_native_expected.h
cmake --build BUILD_DIR --target test_plo4_weighted_native_full
ctest --test-dir BUILD_DIR -R 'test_plo4_weighted_native' --output-on-failure
```

The build requires `BUILD_TESTS=ON`. The control checks native traversal
under fixed initial policies and stored locks. It does not certify native
equilibrium convergence, a complete PLO4 adapter, or unrestricted betting.
