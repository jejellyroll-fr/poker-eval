# FPDB weighted-range comparison

The trial compares the actual pinned FPDB `EquityEngine.evaluate_weighted_range`
with the opt-in `sample_weighted_omaha` API on the same installed wheel and
synthetic ranges. It uses a fixed hero, two or three seats, 10/100/1,000
combos per opponent, flop and river cases, and normal or heavy overlap. The
five-card high/low alias is translated to the name used by FPDB. Six-card
high/low is unavailable in the pinned FPDB revision.

The report includes three seeds, elapsed request time, process peak RSS,
native call counts, equity differences, native rejection counts and standard
errors. FPDB does not expose rejection counts. Timing includes construction
of FPDB weighted pockets and the request, with input generation and imports
excluded. Each route and case runs in a fresh process. Peak RSS covers all
three trials and process setup. Native and FPDB sampling streams differ.
The separate small controls compare both routes with exact rational shares.

Some heavy-overlap ranges have no legal joint support. FPDB refuses these
requests and the bounded sampler reports its attempt limit with zero accepted
samples. Their equity differences are undefined. A difference on a wide
range is a comparison of estimates, not an exact correctness certificate.

On the recorded macOS arm64 / CPython 3.13 run, median request times for
1,000 combos per opponent, three seats and a normal flop were

| Game | FPDB | Bounded | FPDB native calls |
|---|---:|---:|---:|
| PLO4 | 0.935 s | 0.021 s | 19,601 |
| PLO5 | 1.200 s | 0.031 s | 19,485 |
| PLO6 | 1.632 s | 0.042 s | 19,273 |

The largest per-seat difference across completed comparisons was 0.0130.
For heads-up requests the measured gap was much smaller. These timings
describe the recorded machine and synthetic inputs.

```sh
python benchmarks/equity/trial_fpdb_bounded.py \
  --fpdb-equity FPDB_EQUITY_PATH --source-sha SOURCE_SHA --wheel WHEEL_PATH
```

The script verifies the local FPDB module SHA-256. The recorded revision and
wheel and extension hashes appear in the report. The FPDB module is loaded
with a logging shim and is not bundled.

The bounded route returns pot shares and standard errors. FPDB's current
result also contains win, tie and loss counters. The bounded API is therefore
not a drop-in replacement for the complete FPDB result. Preserve the existing
route until a consumer explicitly handles that contract and incomplete
sampling. Use the existing exact path when exact equity is required.
