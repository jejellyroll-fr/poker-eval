# CD-CFR on bounded PLO4 rivers

This #356 experiment extends the Kuhn campaign to the five board identities
in #284. It uses eight weighted private hands per seat, sampled reproducibly
from each board's remaining deck. These are new small ranges, not the full
#284 production ranges. Incompatible deals have zero probability and the
remaining product weights are normalized. The tree permits check or the
listed bet, then fold or call when facing a bet. Pot and bet sizes come from
the source spots. The payoff is net of each player's initial half-pot.

## Semantics and scope

The four arrays represent player 0's root bet, player 1's bet after a check,
player 0's call after check/bet, and player 1's call facing a root bet.
Each iteration traverses every compatible deal and computes counterfactual
action differences. The later player 0 update excludes that player's own
earlier check probability. Regret matching updates either all information
sets or the selected batch. Average strategies are accumulated every
iteration with own reach, including unscheduled information sets.

The native scheduler orders work using the largest positive local
instantaneous regret divided by estimated cost. The cost proxy is the number
of compatible deals touching the hand plus one. It gives initial coverage
and forces overdue work after eight epochs. Each local certificate is
computed with rational arithmetic from the frozen binary64 policy.
Changing the version invalidates the evidence. The stale variant deliberately
submits old evidence and refreshes it before updating. Local gains are never
summed into a global certificate.

An independent rational best response aggregates action values across
indistinguishable opponent hands. Player 0 first chooses the best later
action per hand and then the best root action. Player 1 chooses independently
at the two mutually exclusive information sets per hand. NashConv is the sum
of unilateral gains. Every checkpoint certifies the frozen average and the
native tracker retains the smallest upper bound and its matching policy.
The output includes the identity, policy, interval source and stop reason.
A time limit is cooperative and final certification may exceed it.

The allocation remains heuristic. No convergence or regret guarantee is
claimed for unequal update frequencies. Full traversal is still performed,
so reducing updates does not reduce traversal cost. There is no sampled
estimator or statistical stopping rule in this experiment.

## Protocol and decision

The provisional gate is a 20% reduction in median paired time to target
against uniform CFR, with all pairs reaching the same NashConv target.
Targets are 5%, 2% and 1% of the initial pot. Checkpoints are not
interpolated. The protocol and gate are encoded in the runner. An initial
pilot preceded this gate, so the results are exploratory.

The campaign uses 200 rounds, batches of eight, checkpoints every 20 rounds
and three repetitions with rotated method order. Ablations use unit costs,
an effectively disabled overdue rule, half-frequency certification, stale
evidence, and deliberately inverted priorities. Initial coverage remains
enabled in the long-wait variant. Timing includes traversal, scheduling and
certification. Process peak RSS includes all runs and fixture generation.
Per-method peak memory is unavailable. The report retains individual
checkpoints, visits, timing components and censored targets.

On the recorded host, all 15 pairs reached the 5% and 2% targets. Median
paired speedups were approximately 0.117 and 0.119 respectively. Neither
method reached the 1% target in any pair. The gate fails. Scheduled updates
sometimes improved final certified quality, but the rational local oracle
and scheduling overhead dominated this small experiment. Inverted priorities
produced substantially worse gaps. Do not enable this scheduler by default.
The existing uncertainty scheduler and Lazy-CFR/pruning were not integrated
into this runner, so no comparative performance claim is made for them.

## Reproduction

From the repository root, build `poker_solver` and supply its shared library.

```sh
PE_CD_CFR_LIBRARY=/path/to/libpoker_solver.dylib python3 -m unittest research.cd_cfr.test_plo_river_campaign -v
python3 -m research.cd_cfr.plo_river_campaign \
  --library /path/to/libpoker_solver.dylib --rounds 200 --repeats 3 \
  --output /tmp/cd-cfr-plo.json
```

The checked-in report is `benchmarks/baseline/pe_cd_cfr_plo_rivers.json.gz`.
The tests compare the rational best response with exhaustive pure policies
on a tiny game, check counterfactual derivatives, and exercise stale evidence,
coverage and timeout retention with the native library.

## Related work

[Lazy-CFR](https://arxiv.org/abs/1810.04433) delays information-set updates.
[Regret-based pruning](https://proceedings.neurips.cc/paper/2015/hash/c54e7837e0cd0ced286cb5995327d1ab-Abstract.html)
uses regret bounds to skip branches. The present score uses local evidence
as a heuristic and a separate global certificate for quality. It does not
inherit either method's convergence proof. A useful next experiment would
avoid full traversals and compare against those methods under matched costs.

## Replay saved certificates

Verify the frozen best policies in the recorded campaign without loading
the native scheduler or rerunning training.

```sh
python3 -m research.cd_cfr.replay_plo_certificates \
  benchmarks/baseline/pe_cd_cfr_plo_rivers.json.gz
python3 -m unittest research.cd_cfr.test_replay_plo_certificates
```

The replay reconstructs each weighted game from the pinned spot file,
checks game and policy identities, and recomputes rational best-response
gains for the saved policy. It checks that the saved certificate matches
a best recorded checkpoint. Historical checkpoints have no saved policies
and cannot be independently replayed. Timing and the provisional speed gate
are outside this verification.
# Independent frozen-policy response replay

`research.cd_cfr.replay_plo_certificates` checks saved policy identities and
recomputes NashConv with `response_oracle.py`, independently of the campaign's
closed-form response calculation. The oracle traverses the declared river
tree backwards. It chooses one action per private hand and public history,
using counterfactual reach that excludes the responding player's own actions.
It then evaluates each player's best response against the frozen opponent.
The difference between the two player-zero payoff values is NashConv.

The test compares both implementations on rational policies and checks the
backward induction against exhaustive pure strategies on a two-hand game.
This verifies saved best policies in the synthetic fixture. Historical
checkpoint policies and a general Omaha solver certificate remain outside its
scope.


## Selected update traversal

The v2 campaign indexes compatible deals by information set and computes
counterfactual update values only for scheduled rows. The uniform baseline
continues to traverse all rows. Both paths average policies every iteration.
The local certificate used to rank candidates still traverses all compatible
deals with rational arithmetic. Its cost is included in scheduling time.
The report counts update and local-certificate pair terms separately and
charges the incidence index to preprocessing.

The [v2 report](../../../research/cd_cfr/results/plo_selected_traversal_v2.json.gz)
contains two repetitions on five boards, 80 iterations and batches of eight.
Scheduled updates used 33,198 pair terms versus 131,840 for uniform updates.
The scheduled local certificates still used 131,840 pair terms. At the 5% pot
target the median paired speed ratio was about 0.128x. Neither method reached
the 2% or 1% targets in the recorded pairs. The time gate remains unpassed.
This experiment does not establish a convergence guarantee or a benefit over
Lazy-CFR or pruning.

```sh
python3 -m research.cd_cfr.plo_river_campaign --library /path/to/libpoker_solver.dylib \
  --hands 8 --rounds 80 --batch 8 --interval 20 --repeats 2 --output /tmp/selected.json
python3 -m research.cd_cfr.replay_plo_certificates \
  research/cd_cfr/results/plo_selected_traversal_v2.json.gz
```
