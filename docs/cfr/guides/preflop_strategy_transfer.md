# Preflop strategy transfer metrics (#459)

The active multiway range enumerator rejects products and normalized reaches
that underflow normal binary64 precision. Such inputs cannot be reported as
zero reach or as an exact conditional distribution. Structural zero action
probabilities remain valid and produce the explicit zero-reach result.

`pe_strategy_transfer_assess_v1` is an additive solver-domain contract for
measuring a frozen first-in (RFI) policy after an explicit action mapping into
a target decision with zero, one, or two limpers. It is independent of file
formats, solver backends and user interfaces.

The assessor requires complete source and target context identities, the same
game variant and acting seat, ordered legal action descriptors, both
normalized policies, one explicit target action index per source action, and a
validated mapping hash whenever the contexts differ. A source action with
positive probability that has no target mapping makes the policy
`NOT_TRANSFERABLE`; invalid or duplicate target indexes are rejected. The
current contract accepts RFI as the source (`source_limper_count = 0`) and
records target limper count separately.

It reports raise and total continue frequency separately for the source,
transferred and target-native distributions. If target conditional action EVs
are supplied, it also reports transferred and native local values, signed
native-minus-transfer EV, and transferred-policy regret to the best target
action. Optional standard errors use a conservative absolute-weight sum, so
the bounds do not assume independent action-value errors. Missing EVs leave
frequency results available while economic metrics remain unavailable.

This metric covers one decision context only. It does not evaluate later
responses, multiway best response, NashConv, or equilibrium quality. Adapters
must produce the declared limper count, action vocabulary, context identity,
mapping proof, conditional EVs and their provenance from a matched frozen
scenario. Context and mapping hashes are opaque provenance references; the
assessor validates their format and compatibility declaration but cannot
reconstruct the underlying tree or certify the producer's claims.

The initial C fixture holds the BTN actor and variant fixed while transferring
from an RFI context into one- and two-limper contexts. It checks frequencies,
local EV deltas, conservative uncertainty bounds, rejection of missing action
translations, illegal action indexes, absent mapping proof and actor mismatch.
It uses synthetic values only; no empirical population result is implied.

`benchmarks/solver/preflop_transfer_scenarios.json` adds a versioned six-case
manifest covering Hold'em and PLO4 with zero, one and two limpers. Its validator
checks ordered action histories, limper counts, conditional reach products,
posts and pot totals, the BTN call amount, variant-specific legal raise bounds,
and explicit RFI-to-target action mappings. Mappings may be many-to-one when
the action translation has been validated for that context pair; the manifest
hash binds the declared map, while the structural validator does not prove its
semantic equivalence. The transfer contract combines source probability mass
at the mapped target action. The one-limper Hold'em fixture collapses two
legal RFI raise sizes into its declared legal isolation size. The probabilities
are synthetic path weights for exercising the manifest contract; they are not
population estimates, range-conditioned reach measurements or solver output.

## Optional sampled multiway reach

The active multiway campaign accepts `--reach-samples N` to estimate reach
when exact enumeration exceeds `--max-range-assignments`. The default is off.
Each draw independently samples all six weighted seat ranges, rejects card
collisions, and multiplies the frozen history-action probabilities. Folded
seats retain their private-card blockers. The seed is derived from the
campaign seed and case identity. The exact summary remains unsupported when
its budget is exceeded. A separate `sampled_reach_estimate` contains the
estimated local metrics and intervals when all decision rows are available.

The intervals use a simultaneous Hoeffding bound for legal mass, reached
mass and each BTN combo, at the requested `--reach-confidence` per estimate.
Use `--reach-confidence-scope campaign` to allocate the error budget across
all planned target scenarios, stacks and seed replicates by the union bound.
Targets that use exact reach are included in this conservative count. Reports
record the requested confidence, scope, family size and per-estimate confidence.
The default scope is `case`.
They assume independent draws from the declared ranges. Conditional ratios
remain uninformative when the denominator cannot be bounded away from zero.
Intervals describe sampling uncertainty in reach only. They exclude solver
policy and action-EV uncertainty and provide no global equilibrium certificate.

Run the synthetic PLO4 control with a new output path

```sh
python3 benchmarks/solver/preflop_transfer_sampled_reach.py \
  benchmarks/solver/preflop_sampled_reach_control.json --draws 20000 --seed 459 \
  --confidence 0.95 --exact-max-assignments 100 --output /tmp/pe-reach-control.json
python3 -m unittest discover -s benchmarks/solver -p test_preflop_transfer_sampled_reach.py
```

The recorded [control](../../../benchmarks/baseline/pe_preflop_sampled_reach_control.json)
includes the exact result for comparison. It is a synthetic reach control,
with no population or solver-quality claim.

## Matched sampled and exact campaigns

The [campaign comparison](../../../benchmarks/baseline/pe_preflop_sampled_reach_campaign_comparison.json)
uses six-seat synthetic Hold'em and PLO4 trees at 20, 40 and 100 BB.
The two runs use the same frozen solver inputs and action-EV exports. Of 36
case/stack combinations, 30 had comparable reach estimates and 240 local
metric intervals were checked. All covered the corresponding exact value
in this run. Six cases lacked comparable reach evidence and six further
cases lacked complete decision rows for local metrics. The result
does not establish coverage for future draws or solver EV accuracy.

New comparisons report missing evidence for each requested metric and case.
Exit code 0 means all intervals were checked and covered the exact controls,
2 means at least one interval was violated, and 3 means the comparison was
inconclusive due to missing evidence. The historical v1 report is preserved.
The v3 comparator also checks each BTN combo's conditional reach interval
against the exact history-conditioned weight. Missing combos make the result
inconclusive, and duplicate hands are rejected after card-order normalization.
These intervals share the per-estimate simultaneous confidence budget.
The v4 comparator also requires both paired frequency intervals and checks
their direction labels against the interval and the positive-reach bound.
Missing paired evidence makes the comparison inconclusive. Historical
comparison files retain their original schemas.

Sampled local metrics also report paired target-native minus transferred
frequency changes for raise and continue. They use the same hand weights and
the simultaneous reach intervals. A direction is reported only when the
interval excludes zero and positive reach is established. The exact campaign
comparator checks these paired intervals when present. A decrease describes
the declared target context and mapping, without a population-frequency claim.

With `pe-preflop-tree`, `pe-preflop-solve` and `pe-strategy-transfer-report`
built in Release, reproduce the two campaigns in new output directories.
Set `TOOLS` to their build directory.

```bash
common=(--tree-builder "$TOOLS/pe-preflop-tree" --solver "$TOOLS/pe-preflop-solve"
  --transfer-report "$TOOLS/pe-strategy-transfer-report" --iterations 20 --ev-samples 8
  --holdem-ranges "AsKd,AhKc" AhKc AdKs AcKh QsJd QhJc
  --plo4-ranges "AsKdQhJc,AhKsQdJs" KsQdJhTc QsJdTh9c JsTd9h8c Ts9d8h7c 9s8d7h6c)
python3 benchmarks/solver/preflop_transfer_active_multiway.py "${common[@]}" \
  --output-dir /tmp/reach-sampled --max-range-assignments 1 --reach-samples 2000
python3 benchmarks/solver/preflop_transfer_active_multiway.py "${common[@]}" \
  --output-dir /tmp/reach-exact --max-range-assignments 100
python3 benchmarks/solver/compare_preflop_sampled_reach.py \
  /tmp/reach-sampled/active-multiway-transfer-campaign.json \
  /tmp/reach-exact/active-multiway-transfer-campaign.json --output /tmp/reach-comparison.json
```

Each structural case declares a BTN stack sweep of 20, 40 and 100 BB against
opponents with at least 100 BB. The validator requires the declared base BTN
stack to equal the largest sweep point, requires opponent stacks to cover it,
and checks source and target raise legality at every point. This describes 18
parameter variants; it does not execute them, add stack-specific ranges, or
produce EV observations.

## Remaining work

The scenario manifest is structural input only. The full #459 benchmark still
needs blinds and folded-card conditioning, exact pot and legal-sizing
references from the game engine, blocker-conditioned weighted ranges, native
target solves, paired external oracles, and reproducible sampled uncertainty
campaigns. These fixtures do not complete the issue.
