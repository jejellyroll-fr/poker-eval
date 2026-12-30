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

Run the bounded hand-computed examples with
`ctest --test-dir build -R test_bounty_transition --output-on-failure` after
building `test_bounty_transition`. The bounded policy simulation is documented
in [future-game evaluation](future-game.md). Integration with the utility port
remains separate work under #533.
