# Static subset/rank cache for #354

The benchmark-only C prototype caches the ordering of each opponent's
card subsets by rank and the range boundaries queried by each hero.
Each update rebuilds prefix sums of the current nonnegative reach.
Inclusion-exclusion gives compatible mass and gross showdown share,
including half the tied mass. Both hero and opponent dead-card masks are
handled during layout construction. A changed board, range, or rank order
requires a new layout. Pot changes only rescale the share.

For k hole cards, the layout uses O((H + O) 2^k) storage. Construction
sorts O(O 2^k) rows and performs four binary searches per hero subset.
Each update visits O((H + O) 2^k) entries. The cached prefix subtraction
can lose precision with thin masses or extreme weights. This prototype
has no floating-point residual certificate and is not a solver default.

## Measured replay

The checked-in report covers live CFR+, DCFR and HS30 traces on
`Ks9d4c2hTs`, seed 1, at 512 and 2,000 combos per seat and 20 iterations.
Five repetitions rotate the order after warming each method. Timings
include layout creation, updates and output writes, with Python output
buffers allocated before timing. Static layout is shared across terminal
nodes for each hero. Delta state is retained per terminal, pot and hero.
Memory figures cover persistent operator allocations and exclude replay
buffers and transient allocations. The report includes process peak RSS,
input and library hashes, setup times and maximum observed output errors.

On Apple M5, static replay was approximately 5.1–5.6x faster than full
sweep at 512 and 6.2–6.3x at 2,000. The static layouts used 1,179,792 and
4,608,144 bytes, compared with 222,528 and 865,344 for the delta operators.
This is a kernel replay result. It does not establish a full-solver
time-to-quality gain or certify numerical error.

## Reproduce

Build `pe-plo4-lane-a` and the shared `poker_solver` library in Release.
The following example uses a Unix shell and a shared-library suffix
appropriate to the host.

```sh
cc -O3 -std=c99 -shared -fPIC benchmarks/solver/showdown_static_cache.c -o /tmp/static-cache.so
python3 -m unittest discover -s tests -p test_showdown_static_cache.py
mkdir -p /tmp/static-traces
for n in 512 2000; do
  for alg in cfr+ dcfr hs30; do
    if [ "$alg" = hs30 ]; then
      build/local/tools/pe-plo4-lane-a --board Ks9d4c2hTs --combos "$n" --iterations 20 --exploitability-interval 20 --algorithm dcfr --dcfr-schedule hs30 --reach-trace "/tmp/static-traces/$alg-$n.jsonl" --output "/tmp/static-traces/$alg-$n.json"
    else
      build/local/tools/pe-plo4-lane-a --board Ks9d4c2hTs --combos "$n" --iterations 20 --exploitability-interval 20 --algorithm "$alg" --reach-trace "/tmp/static-traces/$alg-$n.jsonl" --output "/tmp/static-traces/$alg-$n.json"
    fi
  done
done
python3 benchmarks/solver/plo4_static_cache_probe.py --solver-library build/local/src/libpoker_solver.so --static-library /tmp/static-cache.so --trace /tmp/static-traces/cfr+-512.jsonl --trace /tmp/static-traces/dcfr-512.jsonl --trace /tmp/static-traces/hs30-512.jsonl --trace /tmp/static-traces/cfr+-2000.jsonl --trace /tmp/static-traces/dcfr-2000.jsonl --trace /tmp/static-traces/hs30-2000.jsonl --repeats 5 --output /tmp/static-report.json
```

The unit test checks independent pairwise sums for four-, five- and
six-card masks, tied ranks, dead cards and changing non-dyadic reaches.
The replay compares every output with the production full sweep. Larger
ranges, other boards and full-solver integration remain to be measured.
