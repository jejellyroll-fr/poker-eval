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

For a conservative absolute estimate under normal finite arithmetic, let
Q = 2^k, R = OQ and B = Q sum(reach). The prefix magnitude is at most B.
With binary64 epsilon u, use gamma = (R + 8Q + 16)u /
(1 - (R + 8Q + 16)u). Each subset combines at most four prefixes, and
there are at most Q signed terms. The probe uses 4QB gamma for mass and
multiplies it by pot for gross share. The estimate assumes no overflow or
underflow and can be very loose for thin compatible mass. It is not a
game-level exploitability bound. Tests compare adversarial cases with exact
rational sums.

The cache identity consists of the ordered masks, ranks, dead cards and
hole-card count. Callers must rebuild it when any of these change. Action
history, chance and reach weights must be applied to the supplied reach,
and pot scaling is supplied on every update. Rake or other nonlinear payoff
rules require a different payoff operator. A restart recreates the layout
from the same inputs and recomputes all prefix sums from the supplied reach.

## Related work and decision

[Lazy-CFR](https://arxiv.org/abs/1810.04433) delays information-set updates.
[Regret-based pruning](https://proceedings.neurips.cc/paper/2015/hash/c54e7837e0cd0ced286cb5995327d1ab-Abstract.html)
skips branches using regret bounds. Both address traversal scheduling.
[Fast subset convolution](https://arxiv.org/abs/cs/0611101) uses Möbius
transforms on subset lattices. This prototype uses the existing repository's
inclusion-exclusion sweep with cached rank boundaries. No novelty claim is
made for the underlying transform or prefix sums.

Issue #354 specifies a provisional 1.5x median throughput target for
Delta-Sweep against the optimized full sweep on two real traces. The earlier
delta runs missed that target. The static layout is a stronger comparison
and uses substantially more persistent memory. The initial static replay
had no pre-registered memory budget, so it cannot establish a formal go
decision. For a future integration trial, the proposed gate is at most
64 MiB of persistent operator storage per board and at least 1.5x measured
full-solver time-to-quality on two traces. No integration is enabled here.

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
case "$(uname -s)" in
  Darwin) SOLVER_LIB=build/local/src/libpoker_solver.dylib ;;
  *) SOLVER_LIB=build/local/src/libpoker_solver.so ;;
esac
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
python3 benchmarks/solver/plo4_static_cache_probe.py --solver-library "$SOLVER_LIB" --static-library /tmp/static-cache.so --trace /tmp/static-traces/cfr+-512.jsonl --trace /tmp/static-traces/dcfr-512.jsonl --trace /tmp/static-traces/hs30-512.jsonl --trace /tmp/static-traces/cfr+-2000.jsonl --trace /tmp/static-traces/dcfr-2000.jsonl --trace /tmp/static-traces/hs30-2000.jsonl --repeats 5 --output /tmp/static-report.json
```

The unit test checks independent pairwise sums for four-, five- and
six-card masks, tied ranks, dead cards and changing non-dyadic reaches.
The replay compares every output with the production full sweep. The
10,000-combo extension below adds a second board. Full-solver integration
remains to be measured.

## 10,000-combo replay on two boards

The wider replay uses seed 1, five iterations, and CFR+, fixed DCFR and
HS30 on `Ks9d4c2hTs` and `AhQh8c7d2s`. Each trace has 15 terminal events.
Five repetitions include setup and output writes. The report is stored at
`benchmarks/baseline/pe_plo4_static_cache_wide_cfr_traces.json`.

On the measured host, median full/static ratios ranged from 1.55x to 1.59x.
The static layout used 23,040,144 resident bytes for both heroes, below
the proposed 64 MiB per-board gate. Setup took about 92–94 ms of the
101–104 ms median static replay time. Delta replay ratios were 1.06–1.10x.
All outputs passed the probe's comparison checks. These are terminal replay
measurements, and do not establish the full-solver time-to-quality gate.
The short traces make setup amortization especially important.

To reproduce, build the Release targets as above and create fresh trace paths.

```sh
mkdir -p /tmp/static-wide-traces
for board in Ks9d4c2hTs AhQh8c7d2s; do
  for alg in cfr+ dcfr hs30; do
    if [ "$alg" = hs30 ]; then
      build/local/tools/pe-plo4-lane-a --board "$board" --combos 10000 --seed 1 \
        --iterations 5 --exploitability-interval 5 --algorithm dcfr --dcfr-schedule hs30 \
        --reach-trace "/tmp/static-wide-traces/$board-$alg.jsonl" \
        --output "/tmp/static-wide-traces/$board-$alg.json"
    else
      build/local/tools/pe-plo4-lane-a --board "$board" --combos 10000 --seed 1 \
        --iterations 5 --exploitability-interval 5 --algorithm "$alg" \
        --reach-trace "/tmp/static-wide-traces/$board-$alg.jsonl" \
        --output "/tmp/static-wide-traces/$board-$alg.json"
    fi
  done
done
cc -O3 -std=c99 -shared -fPIC benchmarks/solver/showdown_static_cache.c -o /tmp/static-cache.so
python3 benchmarks/solver/plo4_static_cache_probe.py --solver-library "$SOLVER_LIB" \
  --static-library /tmp/static-cache.so \
  --trace /tmp/static-wide-traces/Ks9d4c2hTs-cfr+.jsonl \
  --trace /tmp/static-wide-traces/Ks9d4c2hTs-dcfr.jsonl \
  --trace /tmp/static-wide-traces/Ks9d4c2hTs-hs30.jsonl \
  --trace /tmp/static-wide-traces/AhQh8c7d2s-cfr+.jsonl \
  --trace /tmp/static-wide-traces/AhQh8c7d2s-dcfr.jsonl \
  --trace /tmp/static-wide-traces/AhQh8c7d2s-hs30.jsonl \
  --repeats 5 --output /tmp/static-wide-report.json
```
