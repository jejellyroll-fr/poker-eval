# Weighted blocked PLO4 lock experiment

This #789 research fixture conditions the product of two private range
weights on card compatibility. One of four pairs shares Kc and is excluded.
The three remaining pairs have probabilities 1/2, 1/3 and 1/6. Each has
41 legal turns and 40 legal rivers, giving 4,920 ordered deals. The public
cards are uniform given the private pair. The Python Omaha high evaluator
uses exactly two hole cards and three board cards.

The game starts on Ks 9d 6d with a 10 BB pot, 5 BB sunk per seat,
100 BB behind and no rake. OOP acts first on each street. Check, pot bet
capped by the remaining effective stack, fold and call are available when
legal. Raises are excluded. Three bet/call streets produce a 210 BB pot.
Values are
net BB from before the sunk contributions. The lock fixes OOP fold/call
probabilities to 0.8/0.2 and 0.2/0.8 for the two hands after five checks
and a pot bet. The turn is either 2d or any legal turn, depending on the run.
IP remains free to avoid the path.

Run from the repository root with Python, NumPy and SciPy installed.

```sh
OPENBLAS_NUM_THREADS=1 python3 -m unittest research.node_lock_wave1.test_plo4_blocked_lock
OPENBLAS_NUM_THREADS=1 python3 -m research.node_lock_wave1.plo4_blocked_lock --output /tmp/blocked-2d.json
OPENBLAS_NUM_THREADS=1 python3 -m research.node_lock_wave1.plo4_blocked_lock --lock-turn any --output /tmp/blocked-any.json
```

Output files must be new. A/B are trained with CFR+ and measured using
legal sequence-form best responses. C is an unrestricted OOP response to
the entire frozen B IP policy. Reports include root values, legal gaps,
unrestricted gains, path probabilities, street summaries and range drift.
The `--restricted --exact` options use a floating-point sequence-form LP
on a small public subset. The unit test compares
that LP with CFR+ on a restricted subset.

The committed full-deck runs meet the 0.02 BB gap threshold. Both have
very small B target-path probabilities, so their root differences alone
provide little evidence of a realized lock effect. The any-turn run also
measures the unrestricted response against the frozen opponent. This
fixture does not certify native traversal, raises, persistent storage,
historical averages or unrestricted PLO4 ranges.
