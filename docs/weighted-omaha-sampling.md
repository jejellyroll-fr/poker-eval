# Bounded weighted Omaha sampling

`PokerEval.sample_weighted_omaha` accepts explicit weighted pockets for
Omaha4/5/6 high and eight-or-better. It estimates a single equally eligible
pot. Side pots remain available through `calculate_multiway_equity`.

```python
from pokereval import PokerEval

result = PokerEval().sample_weighted_omaha(
    "omaha85",
    [[("As5s9c9dJs", 2), ("Ad5d8c8d7h", 1)],
     [("KcKhQcQhJc", 1)]],
    board="2c3d4hKsKd", samples=20000, max_attempts=1000000, seed=89,
)
print(result["status"], result["equity"], result["stderr"])
```

Each attempt draws one pocket independently from each seat according to its
weight. Deals colliding with another pocket, board or dead cards are rejected.
This produces the product-weight distribution conditional on legal joint
support. Missing board cards are drawn uniformly without replacement.
No Cartesian product is materialized. Memory scales with the sum of range
sizes. Zero-weight entries are ignored, duplicate pockets and invalid weights
are rejected.

The result includes accepted samples, attempts, rejected attempts, per-seat
mean shares and standard errors. `status` is `complete` or `attempt_limit`.
A partial result uses only accepted deals. With no accepted deals, equity and
standard errors are null per seat. One accepted deal has no standard error.
A high rejection rate may require a larger attempt limit. The sampler checks
Python signals and releases the GIL between batches of at most 1,024 attempts.
The seed is an unsigned 64-bit integer and the default is zero.

Set `profile=True` to include process CPU seconds for native validation,
pocket drawing and collision checks, board drawing, evaluation and
aggregation. Profiling adds clock calls and should be disabled for normal
timing. Other active threads can affect process CPU measurements.

Run the installed-wheel tests with

```sh
python tests/test_python_bounded_omaha.py
```

The tests compare three seeds against independent exact turn enumeration for
all six variants, including blocked weighted ranges and low splits. The
existing exact and range APIs remain unchanged.

The [FPDB comparison](../benchmarks/equity/fpdb_bounded.md) measures the
pinned consumer against the opt-in route and records the result-contract
differences.
