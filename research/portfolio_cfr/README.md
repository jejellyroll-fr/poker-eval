# Portfolio CFR on Kuhn poker

Issue #357 explores local mixtures of regret minimizers. This experiment runs
vanilla regret matching and regret matching plus at every information set.
A fixed-horizon Hedge controller mixes their policies. The reference is
vanilla regret matching. The single-expert controls use the same synchronous,
unweighted traversal and averaging. The plus control is RM+ with unweighted
averaging, not the full alternating, linearly averaged CFR+ algorithm.

## Update and bound

At iteration t, each expert proposes a distribution before the traversal.
The played distribution is their weighted mixture. One traversal of the
played profile produces the same vector of unnormalized counterfactual action
utilities u for both experts. Chance and opponent reach are included. Own reach
is excluded from the utility and used for averaging the played policy.
A zero counterfactual reach gives a zero vector. Each expert updates its own
regrets using u minus its own expected utility. Hedge observes each expert's
expected utility on this same vector. The implementation uses log weights
and a fixed learning rate determined by the declared horizon.

Let B bound the span of u at every iteration, and let R_ref be regret of
the vanilla expert on this shared sequence. For any fixed action a, write
R_play(a) and R_ref(a) for regret to that action. Subtract and add the
reference expert's utility to obtain

    R_play(a) = R_ref(a) + sum_t (sigma_ref,t - sigma_play,t) dot u_t.

The normalized expert rewards have span at most one. Exponential weights
with uniform prior and rate eta gives the second term at most
B * (log(2)/eta + eta*T/8). This holds for the realized adaptive sequence
because the potential inequality applies to each reward vector after the
prediction. Vanilla regret matching gives positive-regret norm at most
sqrt(sum_t ||u_t - sigma_ref,t dot u_t||²), where the scalar is subtracted
from each component. The cross term vanishes by regret matching, including
the uniform fallback when positive regrets sum to zero. A conservative
bound is B*sqrt(A*T) for A actions. Summing positive local regrets gives the
CFR external-regret bound in a finite perfect-recall game, using the
standard counterfactual regret decomposition of Zinkevich et al.,
*Regret Minimization in Games with Incomplete Information* (2007). This
argument applies to synchronous unweighted full-information updates and
own-reach-weighted averages of the played profile. It does not establish a
bound for discounted, sampled, alternating or independently averaged experts.

## Validation and prior work

The test suite checks adaptive bounded feedback, each expert's recentering,
invalid spans, deterministic checkpoint/resume and tampering. It compares
the traversal to the separate exact rational Kuhn implementation in
research/cd_cfr and evaluates frozen policies with exhaustive pure best
responses. The checkpoint stores the horizon, stakes, all expert regrets,
meta weights, played-policy accumulators and iteration.

Regret composition is established prior work. See
[Regret Circuits](https://proceedings.mlr.press/v97/farina19b.html),
[exponential weights](https://proceedings.mlr.press/v76/mourtada17a/mourtada17a.pdf),
and [predictive Blackwell approachability](https://arxiv.org/abs/2007.14358).
The experiment tests this particular mixture and does not claim novelty for
expert aggregation.

## Measurements and decision

Run from the repository root

```bash
python3 -m unittest research.portfolio_cfr.test_kuhn
python3 -m research.portfolio_cfr.benchmark > paired_results.json
```

The recorded [paired results](paired_results.json) use seven rotated runs,
a 3,000-round horizon, checks every 100 rounds and target NashConv 0.02.
The standard bet size 1 is the development case. Bet sizes 0.5 and 2 are
predeclared held-out variants. Time includes exhaustive certification.
The preselected comparator is synchronous RM+. Memory is the peak traced
Python allocation in a separate run, including certification and excluding
the interpreter. The declared budgets are 256 KiB traced allocations and 128 MiB process peak RSS.
The RSS high-water mark includes the interpreter and earlier cases in the same process,
so it is a conservative process-wide measurement. Equal-time results use
a separate 50 ms solve budget and score the final policy outside that budget.
Short timings and single-step overshoot are noisy. Raw samples are retained.

| Bet | RM+ median | Portfolio median | RM+ / portfolio |
| --- | ---: | ---: | ---: |
| 1 | 271.5 ms | 473.3 ms | 0.57 |
| 0.5 | 78.0 ms | 55.4 ms | 1.41 |
| 2 | 16.6 ms | 25.7 ms | 0.65 |

The gate requires 20% lower median time on both held-out cases and the
memory budgets. The recorded run fails the time gate. The raw report
includes process RSS and traced allocations.
Do not promote the experiment. No native solver default changes or PLO4
performance claims follow from these results. The native port, larger
games, additional experts and matched PLO4 certification remain open.

## Weighted PLO4 river pilot

The `plo4` campaign uses the existing weighted river fixture and its exact
rational best-response evaluator. Four hands per seat are sampled
deterministically from each declared board. The game has check, pot bet,
fold and call actions without raises. Incompatible private deals are removed
before normalization. The traversal supplies each local expert the same
unnormalized action-value difference. Own reach weights the played policy
average. The checkpoint binds the fixture identity and all local state.

Run from the repository root

```sh
python3 -m unittest research.portfolio_cfr.test_plo4 -v
python3 -m research.portfolio_cfr.plo4_benchmark
```

The [paired measurements](plo4_paired_results.json) cover five rotated
runs per mode. The development board is `k9_certified`. The two held-out
boards are `a7_dry` and `qj_wet`. The target is NashConv at most 1% of
the pot, checked every 50 rounds with a 1,000-round cap. Timing includes
exact certification. Separate runs measure traced Python allocation and
process peak RSS. The declared traced-allocation budget is 256 KiB.
Equal-time results use a separate 50 ms solve horizon.

The recorded gate failed. The portfolio did not achieve a 20% median
time reduction against the preselected synchronous RM+ baseline on both
held-out boards. Short timing measurements are sensitive to machine load.
The result gives no basis for native promotion. Native integration,
additional experts and larger PLO4 ranges remain open.

## Optional HS15 regret expert

`portfolio_hs15` adds a third local expert to the same RM/RM+ mixture.
It discounts the previous signed regrets before adding the current shared
feedback, using the HS15 alpha and beta schedules with the declared horizon.
The played policy retains the common unweighted own-reach average. This is
an HS15 regret expert, not a full independently averaged HS-DCFR solver.
The reference RM bound still applies to the shared sequence. The Hedge term
uses `log(3)` in place of `log(2)` and makes no regret claim for the
discounted expert itself.

```sh
python3 -m unittest research.portfolio_cfr.test_discounted -v
python3 -m research.portfolio_cfr.discounted_benchmark
```

The [paired ablation](discounted_results.json) uses five rotated runs, the
same four-hand fixtures, 1,000-round cap, 50-round checks and 1% pot target.
It compares synchronous RM+, the two-expert portfolio and the HS15 portfolio.
Timing includes certification. The separate traced-allocation measurement
excludes the interpreter and does not measure process RSS. On the two held-out
boards, the HS15 portfolio took approximately 2.35 and 1.63 times the RM+
median time. All runs reached the target. Short timings are host dependent.
The time gate failed, so no native integration is justified by this ablation.

The [isolated RSS report](discounted_rss_results.json) additionally measures
each mode and board in a fresh process. Peak RSS includes the interpreter,
fixture construction and certification. The 128 MiB RSS limit supplements
the 256 KiB traced-allocation budget. The HS15 time gate still fails on both
held-out boards. Reproduce with
`python3 -m research.portfolio_cfr.discounted_benchmark`.
