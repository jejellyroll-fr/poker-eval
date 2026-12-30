# Independent multiway share controls

The reference in `tests/multiway_share_oracle.py` enumerates explicit weighted
pockets and legal board completions. It multiplies seat weights before
normalizing over jointly legal assignments. Each runout is uniform within its
assignment. The five-card high comparator is independent of the native
evaluator. Omaha uses exactly two hole cards and three board cards. Eight-or-
better low requires five distinct ranks with ace low.

The reference uses integer pot units for splits and rational arithmetic for
weighted shares. It rejects a range with no legal joint support. The current
native range APIs return zero matchups and zero equities in that case, which
must not be interpreted as a valid probability distribution.

## Reproduce

Install the wheel under test in a clean environment, then run

```sh
python tests/test_python_multiway_oracle.py
python scripts/benchmarks/report_multiway_oracle.py --source-sha SOURCE_SHA --wheel WHEEL_PATH
```

The report records the wheel and extension hashes, platform, exact per-
assignment shares and raw native outputs. The checked-in report was built
from the source SHA recorded in the report on macOS arm64 with CPython 3.13.
The CI workflow installs the project into a fresh Python environment on Linux.

The three-seat flop controls use `3h 6d 8c` and the synthetic pockets in
`fixture` in the test file. Legal assignment weights are 2, 2 and 4.
The exact NLHE shares are 27/301, 1095/1204 and 1/1204 across 903 runouts
per assignment. PLO4 shares are 599/2664, 319/592 and 1259/5328 across
666 runouts per assignment.

The sampling checks use three fixed seeds, 40,000 requested iterations and
a predeclared absolute tolerance of 0.025 per seat. Requested iterations are
not a claim of independent effective samples. Raw counts and native intervals
are retained in the report. The earlier FPDB trial and its distinct integer
EV scale are recorded in issue #798.

Additional checks cover four seats, all seat permutations, positive weight
rescaling, blocked hands, dead cards, no joint support, high/low quartering
and decisive fifth/sixth cards in the reference.

The extended installed-wheel matrix in `issue-798-extended-installed.json`
covers PLO5/6 high and eight-or-better with two, three and four seats. It
compares both native APIs with exact rational shares and checks three seeded
samples against the same 0.025 bound. The flop fixture restricts the available
deck with explicit dead cards. These results cover the recorded fixtures and
platform.

The FPDB trial in `issue-798-fpdb-extended.json` exercises the pinned FPDB
weighted-range consumer with a fixed hero for PLO5 high/low and PLO6 high.
That FPDB revision has no six-card high/low route. Its native calls return
integer EV on a 0–1000 scale, so the trial includes quantization in the
tolerance. It uses a logging shim to load the standalone FPDB equity module.

## Reproduce the extended trial

```sh
python scripts/benchmarks/report_multiway_extended.py --source-sha SOURCE_SHA --wheel WHEEL_PATH
python scripts/benchmarks/trial_fpdb_multiway_extended.py --fpdb-equity FPDB_EQUITY_PATH --source-sha SOURCE_SHA --wheel WHEEL_PATH
```

The FPDB script requires the local equity module at revision
`f994fa512a4af6fda0c33a08413096a0b6d0c197` and verifies its SHA-256.
The checked-in reports record the wheel and extension hashes and source
revision. No FPDB source is bundled.
