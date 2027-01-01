# PLO5 and PLO6 river time to quality

This #284 experiment uses a bounded heads-up high-only river game. OOP
acts first. Each player has 5 BB sunk, the pot is 10 BB, stacks behind
are 100 BB, and rake is zero. The tree offers check or pot bet, followed
by check/bet or fold/call as applicable. Raises are excluded.

The three boards are `Ks9d4c2hTs`, `AhQh8c7d2s` and `7c7dJcQs3h`.
Each seat has a deterministic sampled range with nonuniform weights.
The joint prior is the product of those weights conditioned on disjoint
cards. The fixture archive contains the concrete masks and weights.
The smaller sizes are prefixes of the same ranges.

The research solver uses simultaneous CFR+ and DCFR. CFR+ clips regrets
at zero and averages with iteration weights t. DCFR discounts positive
regrets by t^1.5/(t^1.5+1), negative regrets by 1/2, and averages with
t^2. Average policies use own reach. The evaluator computes both legal
unilateral best responses in the finite matrix game. Exploitability is
NashConv/2 in BB. Targets are 0.1%, 0.05% and 0.01% of the initial pot.
Each target uses the first measured checkpoint that meets it. A null
target is censored at the last checkpoint. Solve and verification time
are recorded separately. Matrix construction is reported separately.

The independent Python Omaha evaluator checks the native rank ordering
on small samples for all six board/width combinations. Unit tests also
compare the best-response formulas with explicit pairwise calculations.
The benchmark uses dense matrices and is a research solver, with no
claim of production solver performance. HS-PCFR+ and PDCFR+ are
unimplemented here. The conservative matrix allocation estimate is
40 n² bytes. Runs over 512 MiB are refused before matrix construction.
The 10k, 25k and 40k sizes are therefore unmeasured. Each measured
case and method runs in a fresh process. Its peak RSS includes Python,
matrix construction and temporary allocations. The parent process peak is
reported separately. Persistent array sizes, information-set counts,
float precision and dense matrix-vector operation counts are recorded.
Terminal payoffs are precomputed, so no terminal evaluator runs during
the solve. Runs deliberately stop at the fixed horizon even if a target
was reached earlier. Exploitability is also reported in mbb/game.
HS-DCFR(15) and HS-DCFR(30) are unimplemented in this prototype.

## Reproduce

Build the Release `poker_core` target and adjust the library path for
the host. The following example uses a Unix shell and a shared library.

```sh
cc -O3 -std=c99 -shared -fPIC -Iinclude benchmarks/solver/plo_wide_rank.c \
  -Lbuild/local/src/core -lpoker_core -Wl,-rpath,"$PWD/build/local/src/core" \
  -o /tmp/plo-wide-rank.so
PLO_WIDE_RANK_LIBRARY=/tmp/plo-wide-rank.so python3 -m unittest discover \
  -s benchmarks/solver -p test_plo_wide_time_to_quality.py
python3 benchmarks/solver/plo_wide_time_to_quality.py \
  --rank-library /tmp/plo-wide-rank.so --sizes 512,2000,10000,25000,40000 \
  --repeats 3 --output /tmp/plo-wide-report.json --fixtures /tmp/plo-wide-fixtures.json.gz
python3 benchmarks/solver/plo_wide_time_to_quality.py \
  --rank-library /tmp/plo-wide-rank.so --sizes 512 \
  --checkpoints 8,16,32,64,128,256,512,1024,2048,4096 --repeats 3 \
  --output /tmp/plo-wide-extended.json --fixtures /tmp/plo-wide-extended-fixtures.json.gz
```

The committed reports contain individual repetitions and checkpoint
values. Deterministic algorithms have no stochastic solver seed.
Range generation uses fixed seeds derived from the board, width and seat.
The extended fixture is a prefix of the main fixture.
