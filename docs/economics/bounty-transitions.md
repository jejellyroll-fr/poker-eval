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
rules. The default API rejects self-bounties and eliminated recipients.
For a tournament that pays a self-attributed share to the eliminated player,
`pe_bounty_apply_with_rule` accepts `PE_BOUNTY_SELF_CASH`. That share is paid
entirely in cash even in progressive mode, leaving no balance for the eliminated
player. Shares attributed to other eliminated players remain invalid.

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

### CFR tournament utilities

Create an immutable snapshot with `pe_cfr_tournament_context_create` and
install it with `pe_cfr_set_tournament_utility`. Keep the context alive until
all games using it have finished, then destroy it. The snapshot copies the
blind and ante schedule, currency code, payout schedule and terminal data.
Each terminal records its blind level, eligible seats, progressive bounty
balances, cash rewards and finishing positions. All monetary values must use
the same currency units. Cash rewards enter utility immediately. Bounty
balances are retained as metadata and are not independently valued.

Terminal lookup uses the final stack vector. Distinct outcomes with the same
stacks and different rewards cannot be represented in one snapshot and are
rejected at creation. Unknown stacks and failed stack retrieval cause the
solver and policy evaluation to fail. The adapter supports at most the CFR
player limit. Exact ICM evaluation is limited to eight surviving stacks to
bound recursive work.

Satellite qualification rejects more than 21 paid seats unless every player qualifies.
Conditional rows for the same event must agree on eligibility.

### State-keyed settlements

When two terminal states have identical stacks but different bounty
attribution, create a snapshot with
`pe_cfr_tournament_context_create_indexed` and install it with
`pe_cfr_set_tournament_indexed_utility`. Supply one unique stable CFR
terminal state key per settlement. The game must preserve that key through
the solve and policy evaluation. The snapshot copies the settlements and
their keys. Keep it alive until the game no longer uses the utility.

The indexed lookup never falls back to stacks. Missing keys yield non-finite
utility and cause the solve or evaluation to fail. The stack-indexed API
continues to reject duplicate stacks. Indexed snapshots cannot be installed
with the stack-indexed setter. The generic state-keyed callback is installed
through `pe_cfr_set_terminal_utility_function`; a subsequent legacy utility
setter replaces it. Do not copy its internal utility configuration between
games. The snapshot still values only the declared immediate bounty cash
and static prize EV.
