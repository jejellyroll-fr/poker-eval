# Reach and economic reference

Run from `research/node_lock_wave1` with
`python3 -m unittest -v test_reach_reference.py` and
`python3 reach_reference.py`. The latter prints exact rational results.
The reference is original synthetic code, uses only the Python standard
library, and has no production evaluator or external data dependency.

## Definitions

Player 0's utility is incremental BB relative to one common baseline.
The other player's utility is its negative. At a history, joint reach is
the product of chance reach and both player reaches. Counterfactual reach
excludes the acting player's reach. Each information set aggregates action
utilities using counterfactual reach. Conditional utility is undefined if
that reach is zero, even when a numeric zero would be convenient.
Each history records all three factors. Terminal mass is checked separately.
Shared information-set keys require one common policy, preventing a
decision from conditioning on an unobserved class.

The small solver enumerates deterministic policies after applying behavioral
locks and requires a pure saddle in the resulting game. It refuses a
mixed-only saddle and caps enumeration. It is not a general equilibrium
solver. Off-path policies need not be unique. Deviation gains are computed
by separately enumerating legal unilateral deviations at the root.

## Avoidance and misspecification

The synthetic root offers 3 BB or entry. At the next decision Villain
can exit for 4 BB to Hero or continue to a river check/bluff decision.
A bluff wins 10 BB on a fold and loses 10 BB on a call. A is unrestricted.
B fixes only the river response to 80% fold. C also fixes Villain's
earlier route to 50% avoid and 50% continue. All policies are evaluated
from the same root. Values A/B/C are 3/4/5 BB. The constrained deviations
are zero in each solved game. Unrestricted Villain deviation gains for
B and C are 14 and 15 BB respectively, so neither is a Nash equilibrium
of the original game. This is a deliberately small example, not a PLO4
equilibrium. Against an actual opponent who always continues and folds
40%, C's selected Hero policy earns -2 BB; the legal best response takes
3 BB at the root. The misspecification cost is 5 BB.

## Aggregation and selection

With fixed public opportunity weights 1:4, uniform 80%/80% and heterogeneous
40%/90% policies both yield 80% pooled folds. Their always-bluff value is
6 BB. With observable classes the best values are 6 and 32/5 BB.
Hiding the class forces a common decision and yields 6 BB in both cases.
Changing the gates in the separate selection example gives class weights
1/3 and 2/3 among arrivals, 1/5 and 4/5 among opportunities, and 0 and 1
among observed bets. The own-bet conditional value is 8 BB, the fixed
reference always-bluff value is 6 BB, and the root value is 16/5 BB.
They use different denominators. A separate three-compatible-pair
private-hand example changes Hero's range from (4/5,1/5) to
(10/11,1/11) after an opponent action. Its action mass is 11/20.
No result estimates human behavior or population prevalence.
