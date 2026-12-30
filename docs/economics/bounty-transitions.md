# Immediate bounty transitions

## Terminal utility and CFR

`pe_tournament_terminal_evaluate` combines static ICM for surviving stacks,
explicit finishing positions for eliminated players and immediate cash bounty
rewards. Prize EV, bounty EV and total are returned separately in the payout
currency. Progressive bounty balances remain available from `pe_bounty_apply`
and have no assumed future cash value here. Simultaneous placements must be
resolved by the tournament rules before evaluation.

`pe_cfr_tournament_context_init` precomputes a bounded table of settled
terminals. Install it with `pe_cfr_set_tournament_utility` on a game that
provides `get_final_stacks`. The table and game must cover the same players,
and each stack vector must be unique. Two outcomes with identical stacks but
different bounty attribution cannot be represented by this stack-only port.
Unknown stacks return NaN from the callback. The caller must verify coverage
before solving. This utility may be non-zero-sum and carries no Nash guarantee.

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
