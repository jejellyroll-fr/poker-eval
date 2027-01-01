# Counterexample-guided card refinement on Kuhn poker

Issue #359 starts with a bounded, offline experiment. It merges the two
lowest cards for each player, keeping the betting tree unchanged. A card
has the same bucket at all of a player's histories. This preserves the
player's earlier information in this game. The mapping must cover every
original information set and use the lowest member card as its bucket ID.

## Procedure

Solve the abstract game with synchronous CFR, lift the policy, and enumerate
pure best responses in the original game. Report the restricted abstract
NashConv separately. For witness selection, use the two original-game best
responses and a uniform profile. At each information set, compute action
values weighted by opponent and chance reach, then divide by that reach.
Zero-reach entries are excluded. Compare the action vectors for cards in the
same bucket at the same history. The largest observed difference selects
the next card split. This score is a heuristic and gives no error bound.

Split the selected card at all histories for that player and restart
regret state. Each frozen candidate has its mapping, game identity, policy
and original-game certificate recorded. Retain the candidate with the
lowest original NashConv for rollback. A refinement can worsen the
original-game policy, so the latest candidate is not automatically best.
No accumulated regret is transferred across mappings. The default budget is
six card buckets, with four at initialization. Each snapshot records the
additional buckets and number of information sets. Random selection uses
only structural candidates and does not compute witnesses.

The separate blocker test constructs two equal-equity hands that block
different opponents. Their frozen call probabilities give an action-value
difference of 0.8. The Kuhn experiment itself has no Omaha card blockers.

## Measurements

Run from the repository root

```bash
python3 -m unittest research.cgar.test_kuhn
python3 -m research.cgar.kuhn --rounds 300 > snapshots.json
python3 -m research.cgar.benchmark > research/cgar/paired_results.json
```

[Paired results](paired_results.json) use five rotated runs, a target original
NashConv of 0.03 and 300 CFR rounds per candidate. Bet size 1 is the
development case. Sizes 0.5 and 2 are held out. Time to target includes
earlier solves, witness generation and original-game certification. Peak
traced Python memory is measured in repeated runs up to the first target
checkpoint, or the end of the run if the target is missed. The
uniform baseline starts with one bucket per card. The random baseline
uses a fixed seed and the same possible splits.

| Bet | Witness time to target | Uniform time to target | Witness peak | Uniform peak |
| --- | ---: | ---: | ---: | ---: |
| 1 | 1129.6 ms | 320.5 ms | 42.6 KiB | 26.5 KiB |
| 0.5 | 453.0 ms | 123.0 ms | 42.6 KiB | 26.5 KiB |
| 2 | 23.5 ms | 402.9 ms | 24.6 KiB | 26.5 KiB |

The 20% time or memory gate fails on the held-out cases. Do not promote the
selector. The fixed coarse baseline reaches the target for bet 2 but misses
it for the other cases. Results are small-game Python measurements and do
not establish PLO4 performance. Independent PLO4 witness tests, action
abstraction and justified warm starts remain open.

## Prior work

[Abstraction Pathologies in Extensive Games](https://www.cs.cmu.edu/~kwaugh/publications/aamas09.pdf)
shows why refinement need not improve the lifted strategy. The experiment
uses exhaustive best responses for evaluation and a separate rational Kuhn
oracle in tests. It does not claim a new general refinement guarantee.

## Weighted PLO4 river experiment

The PLO4 pilot uses the same bounded pot-bet river fixtures and exact rational
original-game BR evaluator as the CD-CFR research. Each seat starts with six
weighted hands. The card mapping is shared across both decisions of a seat,
so a player remembers its bucket. The betting tree stays fixed. Each stage
restarts regret state. The original-game certificate selects the best saved
lifted policy for rollback.

The initial buckets use weighted showdown equity. Witnesses include the
current policy, a uniform profile and legal best responses for each seat.
For each comparable decision, the selector compares conditional action
values and excludes zero-reach entries. The score is a heuristic and gives
no bound on original-game error. The report separates restricted abstract
NashConv from original-game NashConv.

Run from the repository root

```sh
python3 -m unittest research.cgar.test_plo4 research.cgar.test_kuhn -v
python3 -m research.cgar.plo4_benchmark
```

[Paired measurements](plo4_paired_results.json) compare fixed, random,
witness and lossless mappings on three boards. The first is for development
and the other two are held out. The target is 1% of the pot in original-game
NashConv. Time includes mapping, solves, witness selection and certification.
Peak traced Python allocation is measured separately. A time-to-target
comparison is unavailable when either method misses the target.

The 20% gate is not established on both held-out boards. The experiment
remains offline. The fixtures are small and do not establish full-range
PLO4 performance. Warm starts and action abstraction remain open.

## Centered advantage ablation

The optional `advantage` split score centers each binary action-value vector
on its mean before comparing hands. Its distance is half the absolute
difference between the two action gaps. Hand-specific additive EV offsets
therefore do not affect the score. The existing harmonic reach weight and
witness set are unchanged. This score is a heuristic.

Run `python3 -m research.cgar.advantage_benchmark` to reproduce the experiment.
The [recorded results](advantage_results.json) use the same three boards and
quality target, with three timing and allocation repetitions. The centered
and raw-value witnesses reached the same best gaps on these fixtures. Neither
reached the target on both held-out boards, so the 20% gate remains unpassed.
The timings are short and sensitive to host load. No warm-start or production
integration is enabled.

## Witness coverage and reach stress

Run `python3 -m research.cgar.witness_stress` to reproduce the
[recorded ablation](witness_stress_results.json). It compares the full witness
set with the current policy, uniform policy and best responses individually,
using three reach filters. Each candidate is certified on the original game
by the independent rational BR. The first board is developmental and the
other two are held out for this diagnostic. The experiment keeps the
existing two-split budget and 200 CFR rounds per candidate.

The reach filters did not change the best gaps on these fixtures. On QJ,
the uniform witness produced a lower best gap than the full set, while the
policy-only witness produced a higher gap. Neither reached the target there.
The result shows sensitivity to witness coverage and supplies no evidence
that a larger witness set improves every refinement. Low-reach behavior
outside these bounded fixtures remains unverified.
