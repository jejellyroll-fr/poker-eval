# Prospective economic factorial v3: matched quads side-card blockers

## Scope

This is a bounded, synthetic PLO4 river design for comparing two side-card
blocker compositions while holding the quads board, made-hand category, pot,
stack, position, action history, opponent range, and legal bet sizes constant.
It does not test transfer across made-hand categories, population behavior,
or real-world profitability. The original v2 artifacts remain unchanged.

The fixture contains six matched positive board families: two each in
development, validation, and final test. Each family contributes a high-removal
hero holding whose two side cards include two remaining tens, and a
low-removal holding whose side cards are 4c5c. Both holdings make quads using
the same two private cards of the board's paired rank. The opponent range
includes every legal two-ten pair with a fixed side-card support plus three
neutral controls. Neutral controls are checked against both hero holdings for
card compatibility. The three splits use disjoint rank-pattern opponent range
families. A separate non-quads negative control is included in each split.

Each positive pair holds the following fields fixed: board, opponent weighted
range, pot (100 chips), effective stack (150 chips), position, unopened river
history, and available bet sizes (50% and 100% pot). Only the two hero side
cards vary. All range entries have unit weight. The independent sampling unit
is the board family; correlated private-hand combinations are not counted as
independent observations.

## Limitation: this design cannot detect a blocker effect

All 12 positive contexts (development, validation and final test) give the hero
a single-combo range that wins the showdown against every compatible opponent
combo (quads), and the native opponent solve knows that combo. Removing opponent
combos cannot change the showdown value, so a zero high-minus-low contrast is
expected by construction. It is evidence neither for nor against a blocker
effect. This is a structural property of the frozen fixture; no validation or
final-test outcome was evaluated, and running those splits could not answer the
question. The frozen fixture and protocol are left unchanged. Confirmatory
execution stays NOT EXECUTABLE. A blocker test needs a new protocol generation
with multi-combo hero ranges, opponent holdings that beat some of them, and
fresh test contexts.

## Frozen preflight

The v3 files were preregistered in `913413cf` and then changed in place in
`47e1064b`, which corrected the fixture, added the `decision_rules` and
committed the native reference solves in a single commit. Git history therefore
cannot show that the decision rules were fixed before the reference solves were
seen. No economic outcome precedes that commit, but the v3 design must not be
cited as preregistered ahead of its reference solves.

The generator is
`research/strategy_generalization/generate_prospective_economic_v3_factorial.py`.
It enumerates the exact Omaha constraint of two hole cards and three board
cards with an independent category evaluator and cross-checks every hero and
opponent hand against the repository's exact ranker. It checks card uniqueness,
board/range disjointness, matched-pair seed identity, range-family separation,
and rejects suit-isomorphic board overlap. Every
positive hand must rank as quads or better and retain at least one compatible
positive-weight opponent hand. Every negative control must have zero eligible
hero hands. Preflight reports structural, positive-weight, compatible-pair,
joint-mass, and normalized-mass fields separately. Realized intervention
coverage remains `NOT EXECUTED`.

The frozen fixture SHA-256 is
`1d5117dc91e17b47feddae29a32c47c98cd739ce1fa552db1f973d30af589c44`. The
protocol SHA-256 before the native references were bound is
`9d3fe6b417f23e7f69a97d650669ee1247cd097db21da8723dbaa606533addc5`; the current
frozen SHA-256 is given below. The
protocol declares all root-action metrics and matched contrasts, prohibits
mixture fitting and winner selection, defines the minimum eligible mass, and
records the small synthetic sample rationale and inference limits. It binds
per-context native profile hashes; no donor or fallback policy is used.
Across all six matched pairs, preflight eligible joint mass is lower in the
high-removal holding than in its low-removal mate. These are exact fixture
counts under the declared unit-weight ranges, not economic outcomes.

Each context also exposes seat-ordered `range0` and `range1`, explicit hero
and opponent seats, and frozen `action_mapping` names so the independent
evaluator can consume the same weighted ranges and action identities.

## Development-only native references

Before any candidate EV inspection, the v3 solver reference plan was frozen at
100 DCFR iterations on the native lane-a binary with the five development
contexts, then executed only on those development contexts. The run record is
`research/strategy_generalization/results/prospective-economic-factorial-v3-native-manifest-v4.json`.
It binds each native tree manifest and target profile by byte hash, the runner
source hash, the lane binary hash, the fixture hash, and the protocol hash that
preceded reference generation. No validation or final-test solver was run.

All five profiles reached iteration 100. The four positive development
references have NashConv about 0.7174729125 chips and exploitability about
0.3587364563 chips. The negative control has NashConv about 2.6307990612 chips
and exploitability about 1.3153995306 chips. These nonzero gaps make the
profiles bounded synthetic opponent references, not equilibrium certificates
or economic outcomes.

The protocol was then extended with the native tree/profile hashes and exact
evaluation source/certifier identities before candidate evaluation. Its
current frozen SHA-256 is
`62d7e80de0f504194c8899b7c29893a083b31fe2329f49e4c1b3136ebadd41bf`.
`execution_status` remains `NOT EXECUTED` because no candidate root-action EV
has been computed. The exact action evaluator is
`research/strategy_generalization/development_action_profile_eval.py`; its
guard requires the current protocol and fixture bytes, all development
contexts, native binary, source map, and tree/profile hashes to match the
frozen identities before the first certifier call.

The protocol's 100%-pot action ID is the canonical native-tree ID `bet:1`; all
five development trees expose exact root actions `check`, `bet:0.5`, and
`bet:1`. The fixture and native reference generation were regenerated after
the compatibility, seed, and split-range corrections.

## Development-only economic execution

After the final source and tree/profile identity check, the frozen runner
`research/strategy_generalization/run_prospective_economic_v3_development_evaluation.py`
executed all three root actions on the five development contexts. The detailed
result is
`research/strategy_generalization/results/prospective-economic-factorial-v3-development-evaluation-v1.json`
(SHA-256 `2eaf54817940613f83488e43c542dfbcd3be57a408fda3c5b40333683089f09d`).
It records that no validation or final-test outcome artifact was read or
evaluated, and no policy mixture or winner was selected.

| Development contrast | Compatible eligible mass: high / low | Check EV high / low | 50% bet EV high / low | 100% bet EV high / low |
|---|---:|---:|---:|---:|
| Board family A | 3 / 6 | 100.716533 / 100.716533 | 100.067758 / 100.067758 | 100.135515 / 100.135515 |
| Board family B | 4 / 9 | 100.716533 / 100.716533 | 100.067758 / 100.067758 | 100.135515 / 100.135515 |

The paired EV differences are at floating-point roundoff (under
`3e-14` chips) for each action. Compatible opponent call probability is about
`0.001355` in both arms. Every compatible opponent combo plays the same strategy
in the committed native profiles, so the lower compatible eligible joint mass in
the high-removal arm cannot change the result (see the limitation above). The
two board families give the same EVs and are not independent evidence. Check has
the highest EV for both arms, by less than the profiles' NashConv.

Applying the frozen policy rules to the four positive development contexts
gives equal-context-weighted mean EVs of `100.067758` chips for strength-only
and blocker-blind 50% betting, `100.392145` chips for the blocker-aware rule,
and `100.716533` chips for an all-check reference. The blocker-aware rule is
`0.324388` chips above strength-only here because it checks the low-removal
arm, but remains `0.324388` below all-check. That delta is the check-versus-bet
difference on the contexts where the rule checks, not a measure of blocker value.

Every fixed-opponent certificate matched the exhaustive pair traversal within
`1e-10` chips; the observed maximum delta is at floating-point roundoff. Native
opponent profiles are bounded 100-iteration runs and the candidate certificates
use the frozen 64-iteration limit. The negative control has no selector coverage
and is only a specificity check.

Deterministic CSV, Markdown, and SVG outputs are under
`research/strategy_generalization/results/prospective-economic-factorial-v3-development-summary-v1/`.
Their manifest SHA-256 is
`26c4bdaf737a03cd4a752ba11c4562a56c4314ea712f9937bc71b2a54f9baba6`.

The files were originally produced with the commands below. Only the first one
is safe to run again: the two `freeze_prospective_economic_v3_references.py`
calls rewrite the frozen protocol in place, and the solver and evaluation steps
need native binaries whose exact bytes are not retained in the repository.

```sh
python3 research/strategy_generalization/generate_prospective_economic_v3_factorial.py
python3 research/strategy_generalization/freeze_prospective_economic_v3_references.py --prepare
python3 research/strategy_generalization/run_prospective_economic_v3_references.py
python3 research/strategy_generalization/freeze_prospective_economic_v3_references.py
python3 research/strategy_generalization/run_prospective_economic_v3_development_evaluation.py
```

## Evaluator supersession

The protocol binds the evaluator source that produced the development results.
The evaluator was later hardened so that its single-context entry point also
compares the native tree and ranges with the fixture. The protocol and results
are unchanged; the record
`research/strategy_generalization/results/prospective-economic-factorial-protocol-v3-supersession-1.json`
names both source hashes. Protocol v3 is therefore NOT EXECUTABLE with the
current evaluator, and any validation or final-test run needs a new protocol
generation frozen beforehand.

## Execution gate and limitations

The preregistration artifact remains immutable with `execution_status` set to
`NOT EXECUTED`; development outcomes live in the separate hash-bound result
artifact above. The runner is restricted to five development contexts, three
frozen root actions, and a 64-iteration certificate budget. Validation and
final-test outcome artifacts remain unopened.

This design can support a narrow descriptive test of T-pair removal for quads
under the declared ranges after the execution gate is met. It cannot answer
whether blocker effects generalize to full houses, flushes, straights,
showdown-strength strata, or other opponent behaviors.
