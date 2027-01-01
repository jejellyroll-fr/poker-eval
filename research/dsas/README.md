# Disjoint-set algebra for three-player high-only terminals

Issue #358 tests sparse subset moments on a bounded offline operator. The
prototype accepts three weighted ranges and comparable hand ranks from a
caller. The PLO4 benchmark uses the independent Python Omaha evaluator
in research/node_lock_wave1/plo4.py. No production traversal is changed.

## Identity

Fix a hero hand H and discard opponent hands intersecting H. For each
opponent, rank category relative to H and subset S, accumulate the weight of
hands containing S. Denote the two moments by B_i(S) and C_j(S). The mass
for categories i and j is

    sum_S (-1)^|S| B_i(S) C_j(S).

For each pair of hands, its contribution is multiplied by the sum of
(-1)^|S| over subsets of their intersection. This sum is one for an empty
intersection and zero otherwise. The nine category cells give legal mass
and hero share. When neither opponent outranks H, the share is one divided
by one plus the number tied with H. Otherwise it is zero. Net utility mass
is pot times share mass minus the hero's investment times legal mass.
The hero's own prior is applied separately when aggregating across hands.

The same joint mass calculation can be applied after multiplying an
opponent's reach by an action probability. A product of separate opponent
marginals would miss their mutual collisions. Tests compare reweighted
masses and centered utility differences against direct enumeration.

## Cost and numerical limits

With H hero hands, B and C opponent hands and k cards per hand, building
moments independently per hero takes expected O(H(B+C)2^k) hash operations
and O((B+C)2^k) temporary keys. This assumes constant-time hashing and
arithmetic. The direct walk takes O(HBC) time and streams its pairs.
The moment cap applies to each map and raises an explicit error. The cap
does not bound Python object overhead. Exact rational arithmetic preserves
the identity. Floating-point subtraction can lose small residuals. The
prototype falls back to the direct walk for a hero if a cell's absolute
sum is at most 1e-12 of the sum of absolute terms. This heuristic catches
the tested cancellation case and provides no general error certificate.
Fallback can restore cubic cost. Moment sums use compensated summation for floating weights. Overflow or severe
cancellation falls back to exact rational enumeration of the supplied floats.
This can be expensive and does not provide a general error certificate.

## Evidence and decision

Run from the repository root

```bash
python3 -m unittest research.dsas.test_operator
python3 -m research.dsas.benchmark > research/dsas/paired_results.json
```

[Recorded measurements](paired_results.json) use a fixed PLO4 river board,
seed 3582026, equal range sizes, nonuniform weights and three alternating
runs. Both operators receive the same precomputed ranks. Rank generation
is reported separately and uses a shared evaluator cache. The direct
Python triple walk caches ranks and checks masks. Memory is the peak traced
Python allocation during each operator call, excluding input and rank
caches. These are prototype measurements, not comparisons with the native
optimized C triple walk.

| Combos per seat | Direct | Sparse | Speedup | Fallback heroes |
| --- | ---: | ---: | ---: | ---: |
| 16 | 0.65 ms | 2.33 ms | 0.28x | 0 |
| 32 | 6.27 ms | 9.46 ms | 0.66x | 1 |
| 64 | 40.0 ms | 44.6 ms | 0.90x | 5 |
| 128 | 365 ms | 230 ms | 1.59x | 20 |

The proposed 2x gate at two sizes fails. The sparse operator also uses
substantially more temporary memory. Do not enable it in the solver.
The exact rational tests cover opponent collisions, ties, zero support,
seat permutations, conservation and skewed weights. A native traversal
integration, side pots, high/low and wider-hand benchmarks remain open.

## Prior work

[Fourier meets Möbius](https://arxiv.org/abs/cs/0611101) gives fast
subset-convolution algorithms on a dense subset lattice. This experiment
uses sparse moments for a particular compatibility sum. It does not claim
a new general convolution algorithm or an efficient dense 52-card transform.
Square-free polynomial multiplication also eliminates overlapping cards,
but its intermediate support can grow with the number of disjoint unions.

## Counterfactual betting feedback

`feedback.py` extends the bounded operator to a three-player river tree.
Players can check or make one fixed bet, and each other player can fold or
call. All begin with one unit invested. There are no raises, side pots or
high/low splits. Folded cards still block other hands.

For each public decision and private hand, the counterfactual action value
sums terminal utility over legal joint deals and all other players' action
probabilities. The acting player's earlier actions and the forced action are
excluded. Any later decisions by that player follow the supplied policy.
The joint prior is normalized once over compatible triples. Regret is the
action value minus the policy-weighted value. The sparse operator omits the
hero prior in its per-hand output, so the feedback layer applies it explicitly.

The exhaustive reference enumerates legal private triples and complete
terminal paths. Tests compare counterfactual reach, action values, regrets
and synchronous regret-matching policies across iterations. The tests include
asymmetric weights, ties, collisions, zero support and folding. Run

```sh
python3 -m unittest research.dsas.test_operator research.dsas.test_feedback -v
```

This is an offline traversal control. It does not enable a multiway solver
shortcut or imply a two-player equilibrium guarantee. The sparse benchmark
still fails its speed gate, so production integration remains disabled.

Feedback converts float inputs to exact binary rational values and normalizes
action mixes after validation. This avoids underflow of joint support and
overflow in regret normalization. The default work limit bounds the number
of hero/leaf sparse calls. Float input tolerance is 1e-12 before normalization.

## High-only side-pot settlement

`side_pots.py` adds an offline three-seat settlement control. Contributions
are divided into layers at each distinct invested amount. Folded seats
contribute chips and retain their card blockers, but cannot win a layer.
Uncalled excess is refunded to its contributor. Each contestable layer uses
the same sparse operator with ranks restricted to its eligible seats. Gross
and net utility masses exclude the hero's own prior weight.

```sh
python3 -m unittest research.dsas.test_side_pots \
  research.dsas.test_operator research.dsas.test_feedback
```

The exhaustive legal-triple settlement checks weighted asymmetric ranges,
ties, refunds and folded blockers. Rational payouts split ties exactly.
Discrete odd-chip rules, high/low, more than three seats and betting-tree
integration remain unsupported. Repeating sparse calls per layer adds cost.
No speedup or production readiness is claimed.

## Asymmetric and collision stress

Run `python3 -m research.dsas.asymmetric_stress` to reproduce the
[stress measurements](asymmetric_stress_results.json). The cases vary range
sizes, share opponent support, eliminate all legal opponent pairs, or use
skewed weights. Ranks are precomputed outside the timed operator calls.
Both operators are checked at the same relative tolerance. Peak traced
allocation excludes the input ranges and rank generation.

Across base sizes 16, 32 and 64 the sparse operator remained slower than
the direct Python walk in all four cases. Shared support and zero joint
support triggered direct fallbacks for some heroes. These cases reinforce
the negative gate result and leave native integration disabled.
