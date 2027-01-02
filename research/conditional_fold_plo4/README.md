# Conditional fold oracle

Run `python3 -m research.conditional_fold_plo4.oracle` from the repository root.
The output contains the fixture digest, exact rational values and strategy
witnesses. Run `python3 -m unittest tests.test_conditional_fold_plo4` for the
independent grid checks and constraint tests.

The synthetic HU PLO4-high game starts with 10 BB in the pot, 100 BB behind
per player and no rake. Both streets check through, then OOP checks and IP
bets pot. The two ordered boards share turn 2d and have rivers 3d and 3s.
The private hands and flop come from the restricted vector control. Compatible
private pairs have equal weight. IP always calls a pot raise and cannot
re-raise in this abstraction. Showdowns use exactly two hole cards and three
board cards through the independent Omaha ranker.

The reference facing-bet exposure is 1:4 across boards. A row is one OOP
hand on one board, weighted by the declared exposure and compatible pair
count. Values are net BB after the equal initial 5 BB contributions.
Fold returns -5 BB, call returns 30 times equity minus 15 BB, and a pot
raise followed by a call returns 90 times equity minus 45 BB.

The oracle enumerates pure policies and vertices with one mixed row.
It supports a single weighted fold interval over at most eight rows, with
up to three legal actions per row. Per-board targets solve each board
independently. The output also gives the minimum attainable value under the
pooled target. Fixed per-hand policies can be evaluated directly with
`evaluate`. A descriptive percentage alone never creates a policy.

Exposure is owned by the caller and must be recomputed if upstream play
changes. Zero total exposure abstains. The oracle does not optimize upstream
play or solve a two-player equilibrium. Passing an aggregate constraint to
a fixed-strategy backend is unsupported.

## Fixed profile and finite-model impact

Run the comparison and its exact tests from the repository root.

```sh
python3 -m research.conditional_fold_plo4.profile_comparison
python3 -m unittest tests.test_conditional_fold_profile_comparison
```

The #789 vector control's explicit 80% fold / 20% call lock on turn 2d
is projected onto the four rows of this fixture, with zero raise probability.
The comparison uses the same fixed opponent and economics for the fixed
policy, per-board constraints and pooled constraints. It does not evaluate
the complete #789 equilibrium or transfer an aggregate target to a lock.
There are two boards and two private hands per board, with eight compatible
pair-board combinations. In this control all four rows have the same
showdown equity, so the attainable range of -1 to 5 BB comes from the
unrestricted call/raise choice. The per-board and pooled maxima coincide.

To replay the fixed policy and the pooled maximum witness using the #558
native root-impact evaluator, build that executable and run

```sh
python3 -m research.conditional_fold_plo4.impact --evaluator /absolute/path/to/pe-population-robust
PE_POPULATION_ROBUST=/absolute/path/to/pe-population-robust \
  python3 -m unittest tests.test_conditional_fold_profile_comparison
```

The impact report uses two synthetic reach models. The second scales the
first board's exposure by 1/4 and replays the same witness. The nominal
paired gain is 6 BB and the shifted gain is -18/17 BB. The shifted witness
folds 16/17 of facing mass and therefore fails the original 4/5 target.
The separate shifted solve in the comparison restores feasibility.
The native test is skipped when the executable is not supplied. No observed
population counts or two-player equilibrium are inferred.

## Unequal-equity control

Run `python3 -m research.conditional_fold_plo4.weighted` for the
versioned fixture and exact witnesses. Run
`python3 -m unittest tests.test_conditional_fold_weighted` for the
independent bounds.

The second fixture uses two weighted hands per player. One private pair is
blocked by Tc. The three compatible pair weights are 9, 6 and 4 on each
board. The first OOP hand has equity 3/5 on 2d–3d and 1 on 2d–2c.
The second OOP hand loses on both boards. The opponent calls raises.
The supplied board exposure is 1:4. At a fold target of 4/5, the pooled
maximum is 5 BB and the per-board maximum is 89/25 BB. The tests verify
both witnesses with independent upper bounds using fold bonuses of 50 BB
for the pooled problem and 14 and 50 BB for the individual boards.

These are restricted fixed-opponent values. The control does not certify
upstream sensitivity or a two-player equilibrium.

## Weighted upstream sensitivity

Run `python3 -m research.conditional_fold_plo4.weighted_reach` and
`python3 -m unittest tests.test_conditional_fold_weighted_reach`.
The declared 1:4 board exposure and compatible hand weights define a joint
prior. OOP checks with probability one in the reference model. In the shifted
model OOP checks with probability 1/4 on the first board and otherwise leads pot.
IP always bets after a check and calls a lead or raise. These are fixed synthetic
upstream policies. Root values include the lead branch and are measured per
initial opportunity. Fold rates are conditional on reaching the facing-bet node.

The reference optimum has 5 BB root value and a 4/5 fold rate. Replaying its
policy under the shift gives 107/19 BB and a 13/17 fold rate, with 17/20 of
the initial mass facing a bet. The shifted policy violates the target. Solving
again under the new exposure restores 4/5 and gives 157/38 BB root value.
The shifted optimum is checked against an independent dual bound. Zero facing
mass abstains. This comparison holds upstream policies fixed and does not
certify a joint equilibrium.

## Explicit locks with a fold interval

Run `python3 -m research.conditional_fold_plo4.locked_interval` for the
weighted PLO4 fixture and `python3 -m unittest tests.test_conditional_fold_locked_interval`
for the focused checks. The report fixes one complete per-combo distribution
and finds the minimum and maximum value under a pooled fold interval. Other
rows retain their legal call and raise choices. The fixed contribution is
subtracted from the allowed fold mass before solving the remaining rows.

Conflicting locks or an unreachable interval are infeasible. Zero total
facing mass abstains. Identical repeated locks are accepted. The caller owns
the reference exposure and must recompute it after upstream changes. These
witnesses do not define a two-player equilibrium or a frozen policy for an
aggregate target.

Each optimal result includes an independently checkable bound and an
optimization residual. Let `s` be 1 for maximization and -1 for minimization,
`M` the total exposure, and `lambda` the reported multiplier. Set `t` to the
upper fold bound when `lambda >= 0`, or the lower bound otherwise. Start the
signed bound with `lambda * t * M`. For each free row add its weight times
`max_action(s * value - lambda * is_fold)`. For a locked row use the
distribution-weighted mean of the same adjusted values instead of the maximum.
Divide by `M` and multiply by `s` to recover `bound_bb`. Equality with the
feasible policy value certifies optimality under the supplied exposure.

## Portable economics for the weighted fixture

[weighted_economics_v1.json](weighted_economics_v1.json) contains the game
specification, ordered boards, weighted private ranges, legal actions,
facing-mass rows and exact rational action values in BB. It also contains
explicit fixed, per-board and pooled policy witnesses. Rational values are
strings accepted by Python's `fractions.Fraction`. Policy probabilities
follow the order in `economics.actions`. Each row is identified by its
ordered turn/river and OOP hand index in the first range.

The `economics_sha256` hashes the UTF-8 JSON encoding of `economics` with
sorted keys, compact separators and ASCII escaping. Each optimality proof
provides a multiplier `lambda` and a bound. For target `t`, action value
`v`, and fold indicator `f`, the maximum bound is the weighted mean of
`max_action(v + lambda * (t - f))`. The minimum uses `min_action`.
Equality with a feasible witness proves optimality for the stated fixed
opponent and weighted exposure. Per-board proofs use only that board's rows.

```sh
python3 -m research.conditional_fold_plo4.export_economics \
  --verify research/conditional_fold_plo4/weighted_economics_v1.json
python3 -m research.conditional_fold_plo4.export_economics --output /tmp/weighted-economics.json
python3 -m unittest tests.test_conditional_fold_economics_export
```

The export is suitable for independent synthetic-economics checks by
`poker-claims-lab`. It contains no population observations or claims about
real players. Changed upstream reach requires recomputing the weights and
certificates.

## Private-hand dependent upstream reach

Run `python3 -m research.conditional_fold_plo4.joint_reach` and
`python3 -m unittest tests.test_conditional_fold_joint_reach`.
The joint prior retains both private hands and the ordered board. OOP check
and IP bet probabilities are supplied per board and own hand. Each compatible
pair is reweighted by both probabilities before computing the OOP conditional
showdown equity. The forward evaluation independently sums the game tree over
private pairs, including leads and checked showdowns. IP calls leads and
raises in this fixture.

The report compares replaying the reference policy with resolving pooled and
per-board constraints under the changed reach. Unreachable rows carry zero
mass and their action values are placeholders. Zero total facing mass
abstains. The policies are fixed synthetic inputs and do not establish a
joint equilibrium.

## Shared policy across fixed reach scenarios

Run `python3 -m research.conditional_fold_plo4.shared_policy` and
`python3 -m unittest tests.test_conditional_fold_shared_policy`.
The recorded output is [shared_policy_v1.json](shared_policy_v1.json).
One continuation policy must meet the fold target in both the nominal and
shifted upstream scenarios. Its objective is conditional utility in the first
scenario. Each scenario retains its own facing mass and conditional values.
Direct private-pair tree replay checks the resulting fold rates.

The bounded solver enumerates simplex supports and independent active
constraints with rational arithmetic. A vertex has at most as many free
probabilities as active constraints after eliminating row sums. It supports up
to four matching information sets and three fixed scenarios. A scenario with
zero facing mass causes abstention. The report also includes separately optimal
policies for comparison. This calculation does not optimize upstream play or
establish a joint equilibrium.

## Attainable root EV under shared constraints

`shared_ranges_v1.json` reports the minimum and maximum root EV in each
upstream scenario among continuations satisfying the fold target in every
scenario. Each endpoint includes its own complete shared policy and direct
private-pair replay in both scenarios. Different endpoints need not be
attainable by the same policy. The upstream policies remain fixed.

The bounded rational vertex enumeration optimizes the chosen scenario's
conditional value. Since its facing mass is fixed and positive, root value
is an affine increasing function of that conditional value. The report checks
this relationship against the direct replay. This does not optimize upstream
decisions or establish a two-player equilibrium.

Each endpoint includes a dual certificate. For a maximum use sign `s = 1`,
and for a minimum use `s = -1`. For each row and action, take the signed
objective value `s * weight * action_value / objective_total_weight` and
subtract the sum over scenarios of `lambda[j] * weight[j] * (is_fold - target)`.
Sum the largest adjusted value in each row, then multiply by `s` to recover
the bound in the report. The witness satisfies every equality, and its
conditional value equals the bound. The dual search uses intersections of
action-tie planes independently of the primal vertex enumeration.

```sh
python3 -m research.conditional_fold_plo4.shared_ranges --output /tmp/shared-ranges.json
python3 -m unittest tests.test_conditional_fold_shared_ranges
```

## Shared intervals with certificates

`shared_interval_v1.json` records both endpoints for each fixed upstream
scenario under a shared 25–75% fold interval. Each endpoint includes a policy,
direct tree replays and a dual certificate. The input rows, action order and
specification digest are included. Generate it with

```sh
python3 -m research.conditional_fold_plo4.shared_interval --output /tmp/shared-interval.json
python3 -m research.conditional_fold_plo4.shared_interval --lower 1/2 --upper 4/5
python3 -m unittest tests.test_conditional_fold_shared_interval
```

For each scenario the fold mass must lie between the bounds times the total
facing mass. The lower constraint uses `weight * (lower - is_fold)` and the
upper uses `weight * (is_fold - upper)`, each with a nonnegative multiplier.
An equality uses one signed multiplier. Subtract the multiplier-weighted
constraints from the signed, normalized objective action values and sum the
largest adjusted value per row. The resulting bound must equal the feasible
witness value. The verifier checks this directly without enumerating primal
vertices. The upstream policies and denominators remain fixed in each scenario.
