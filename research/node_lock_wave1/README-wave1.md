# Wave 1 verification

The independent `exhaustive_control` enumerates all eight pure Hero policies
at each street and fold probability. The native test exports forced-action
values and traversal regret gaps for comparison. Ties are retained in the
reference. Run `ctest --test-dir build -R test_multistreet_exhaustive_control
--output-on-failure` after building `test_multistreet_lock_vector`. For a JSON
report, run `python3 -m research.node_lock_wave1.exhaustive_control --native
/path/to/test_multistreet_lock_vector`. Values are incremental BB, tolerance
1e-8. Missing cases, duplicate cases and divergent values fail verification.

The shared inputs and tolerances are recorded in \`common-contract-v1.json\`.
The analytical control exercises the RAM full-vector traversal through
\`tests/test_multistreet_lock_vector.c\`. Run the registered CTest target
\`test_multistreet_lock_vector\` in a test-enabled build. The test explicitly
resets stored regrets and averages after changing a lock. Raw storage flags
do not promise automatic invalidation.

The lock validation and ancestor/sibling checks are in
\`tests/test_pe_traversal_vector.c\`. The independent PLO4 enumeration and
restricted strategic game are described in [README.md](README.md).
The separate reach controls are described in
[reach-reference.md](reach-reference.md). Run their Python tests from the
repository root with \`python3 -m unittest discover -s research/node_lock_wave1 -p
test_reach_reference.py\`. The PLO4 tests live in \`tests\` and are described
in the PLO4 README.

## Provenance

The traversal changes, tests, reference models, generated synthetic fixtures
and documentation were produced with Codex assistance for issue #789.
The source is the public issue specification and the existing repository
interfaces. The numerical references use original synthetic inputs. Existing
repository licensing and notices apply to modifications. The optional
strategic linear program calls SciPy/HiGHS as an installed dependency.
No external solver data or private histories are included.


## Review controls for the restricted vector game

The traversal tests use a deliberately different callback at the locked
node. The independent evaluator receives the intended locked policy
separately. The analytical test also clears the lock and checks that the
decoy changes the ancestor update.

Set `PE_WAVE1_PROFILE_PREFIX=/path/to/profile-` when running
`test_plo4_multistreet_solve` to export complete A/B/C profiles. Run
`python -m research.node_lock_wave1.plo4_profile_analysis profile-A.csv profile-B.csv profile-C.csv`
from the repository root to reproduce street decision-visit EV, conditional
hand distributions and action drift. Street mass counts decision visits,
so it can exceed one. Public-history comparisons report undefined conditional
distributions when either reach is zero. The frozen A policy CSV must cover
every opponent information set, including zero-reach sets. The log checker
requires exactly one result per mode.


## Per-combination propagation control

The vector control also locks the two OOP river combinations to distinct
fold probabilities, 0.8 and 0.2. The independent rational evaluator gives
root EV 81373/5120 BB and root action gaps 3433/640 and 987/160 BB for
the two hands. The native test checks the gaps and zero locked regrets
against those values. This fixture has disjoint private cards and a restricted
two-turn, two-river chance law. It does not certify full-deck PLO4.
Run `python3 -m unittest tests.test_node_lock_plo4_vector_reference` and
the `test_plo4_multistreet_vector` CTest target to reproduce the checks.
# Legal best responses for the restricted vector control

Run `python3 -m research.node_lock_wave1.plo4_best_response` from the
repository root. The oracle freezes the opponent's per-combo policy at every
decision, updates hidden-hand weights after observed actions, and maximizes
only after summing over those hands. The two public turns and rivers are
restricted to the same cards as the vector control.

The output includes the OOP response with the target lock enforced, the
unrestricted OOP response, and the IP response to the locked OOP policy.
Values are net BB on the control's common baseline. These are responses to
fixed opponents. They do not certify an equilibrium or a native solver run.
The tests compare fixed-profile values with the independent vector reference
and check that access to the opponent's private hand produces an upper bound.
The native `test_plo4_multistreet_vector` also compares both players' best
response values against the oracle. For the three tested locks, the OOP
response is 383/8 BB and the IP response is -5409/1600 BB. These values
are unchanged across the tested locks. Fixed-profile values and ancestor
action gaps also check lock propagation.
An additional fixed IP policy exercises upstream sensitivity. With IP
checking or folding on earlier streets and betting or folding on the river,
the constrained OOP values are 15 BB for a call lock, 10 BB for a fold lock
and 23/2 BB for the mixed lock. The unrestricted response is 15 BB.

## Full-deck chance for the fixed-profile control

Run `python3 -m research.node_lock_wave1.plo4_full_chance` to enumerate all
41 × 40 legal ordered turn/river pairs for each of the four disjoint private
hand pairs. The report includes exact rational root and root-action values,
the target decision's joint reach and a digest of the declared fixture. The
restricted card subsets are checked against the earlier independent control.
The betting vocabulary remains check, pot bet, fold and call. This is a
fixed-profile reference. Native traversal and equilibrium certification over
the full deck remain open.

Run `python3 -m unittest tests.test_node_lock_full_chance -v` for the pinned
values, reversed street order and unreachable-lock checks.
## Frozen-opponent response

Run `python3 -m research.node_lock_wave1.plo4_frozen_response` with SciPy
installed. Mode A solves the unrestricted restricted-runout game. Mode B
fixes the OOP river policy while both players remain free elsewhere. Mode C
computes an unrestricted OOP best response to the entire B IP policy.
The same IP realization is used at every decision in B and C.

The report includes the fixture digest, LP residuals, root EV, admissible
and unrestricted deviation gains, target path mass, street decision
frequencies and conditional EVs, and range drift at shared decisions.
Use `--details` for reachable information sets with individual policies,
reach and conditional action values. Street summaries weight each decision
by its joint reach. Range drift uses total variation of the acting player's
hand distribution conditional on the public decision.

This sequence-form calculation uses the restricted public cards and betting
in `plo4_modes`. It does not certify full-deck play or a native solve.

Use `--vector-control` to solve A/B/C on the same restricted 2x2 hand and
2x2 public-card tree as `test_plo4_multistreet_vector`. This variant has
no raises and uses the per-hand 0.8/0.2 fold lock. The fixed-profile
valuation and root action gaps are checked against the independent rational
control. The equilibrium may avoid the locked path entirely.

The exhaustive control JSON includes SHA-256 digests of the shared contract and native executable. Native negative controls perturb the river payoff and skip river propagation. The resume test also checks stale average detection and reset.
