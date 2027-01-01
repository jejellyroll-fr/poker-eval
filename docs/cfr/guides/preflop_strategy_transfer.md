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
