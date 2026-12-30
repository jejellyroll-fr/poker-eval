# Full-chance PLO4 with bounded raises

The CFR+ reference supports the same pot-raise abstractions as the
sequence-form river-raise experiment. Run

```sh
OPENBLAS_NUM_THREADS=1 python3 -m research.node_lock_wave1.plo4_full_cfr \
  --full-deck --swap-seats --raises all --iterations 1000 \
  --tolerance 0.02 --output-dir /tmp/plo4-full-raises
python3 -m unittest tests.test_plo4_raised_cfr -v
```

NumPy and SciPy are required. The report directory must be fresh. The
restricted test compares multi-action CFR+ against the sequence-form LP.
The full-chance run enumerates 6,560 ordered deals from four disjoint hand
pairs, with one legal pot raise per street, a 10 BB pot and 100 BB stacks
behind. Other bet sizes, short all-ins and further raises are excluded.
The locked row assigns zero probability to raising.

The recorded run has fixture SHA-256
`c13bc5effae74cf688b9eab5aca47f7d46a41c40b43601b94ee43d74178a5551`.
Both A and B stopped at 200 iterations with legal gaps of approximately
0.007274 and 0.007281 BB. The OOP root values were -5.003847 and
-5.003799 BB. C, a best response to the frozen B opponent, was
-4.998496 BB. The B locked path probability was approximately
0.00001365. The root difference is below the certified gap tolerance
and does not establish a material lock effect. The restricted-card
experiment exercises a reachable lock. These results do not certify
native full-deck traversal or unrestricted pot-limit betting.
