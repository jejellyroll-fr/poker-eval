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
are retained in the report. The FPDB trial and its distinct integer EV scale
are recorded in issue #798 and were not rerun for this report.

Additional checks cover four seats, all seat permutations, positive weight
rescaling, blocked hands, dead cards, no joint support, high/low quartering
and decisive fifth/sixth cards in the reference. Native PLO5/6 route evidence
is tracked in #797 and still needs integration with this weighted matrix
after those routes land. This report does not certify those native routes.
