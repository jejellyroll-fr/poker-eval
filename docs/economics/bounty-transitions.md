# Immediate bounty transitions

`pe_bounty_apply` applies a settled hand to fixed or progressive bounty
balances. Supply stacks in chips and bounty balances in one currency. The
caller supplies knockout attribution from the hand settlement and tournament
rules. This includes any side-pot and tied-pot allocation. Each newly
eliminated player's shares must sum to one and can only name surviving,
different recipients. Previously eliminated players cannot reenter.

For example, a 30-unit bounty split equally between two survivors in a
progressive event with a 50% cash fraction pays each 7.5 units immediately and
adds 7.5 units to each survivor's bounty. Fixed mode requires a cash fraction
of one and pays the full amount immediately. These are explicit supported
rules. Events with self-bounties or eliminated recipients need a different
settlement model and are rejected by this API.

`pe_bounty_mystery_moments` takes the distribution conditional on one eligible
knockout and returns its mean and variance. It does not infer eligibility,
hidden rewards or how multiple rewards are correlated. Prize EV, qualification
utility and future bounty value remain separate from these immediate amounts.

`pe_bounty_mystery_conditional` resolves a caller-supplied distribution by
event state, recipient and eligibility mask. Missing, duplicate or inconsistent
entries fail. The caller defines the event states and any correlation between
simultaneous rewards. No room-specific reward schedule is assumed.

`pe_icm_satellite_qualification` returns each positive-stack player's
probability of earning one of the specified seats. For CFR, initialize the
existing utility context with `pe_cfr_satellite_context_init` and install it
with `pe_cfr_set_icm_utility`. Utilities are in qualification units. The ICM
recursion has the same factorial cost as the standard calculator. The CFR
adapter assigns already-busted players remaining payouts in input order, so
simultaneous eliminations requiring a different placement must be settled by
the caller before using it.

Run the bounded hand-computed examples with
`ctest --test-dir build -R test_bounty_transition --output-on-failure` after
building `test_bounty_transition`. The bounded policy simulation is documented
in [future-game evaluation](future-game.md). Integration with the utility port
remains separate work under #533.

Satellite qualification rejects more than 21 paid seats unless every player qualifies.
Conditional rows for the same event must agree on eligibility.
