# Ordered river selection

The offline selector resolves ordered turn/river pairs against explicit #455
port identities. It never mutates the solver. A request names the actor,
ordered action history, tree and baseline digests, strategy generation and
one selection mode. Cards in a runout retain their order.

The port adapter requires an explicit `ordered_river_rules` declaration on
the game and a bound projection digest on each target node. Target nodes must
declare their street and ordered board. The adapter follows actual port edges
from the root to check the action history, and checks actor, infoset and action
order. The producer remains responsible for complete combo and bucket
membership, correct card/suit projections and reach weights. A projection does
not certify the completeness of a production tree.

The native store writes to independently owned v3 storage using the existing
locked-value and infoset-flag contracts. It validates selected combo columns and
publishes a staged copy atomically. Unselected columns use the native `-1`
sentinel with `PE_INFOSET_PARTIAL_LOCKED`; complete infosets use
`PE_INFOSET_LOCKED`. A fixed per-combo policy or an explicit
node policy with uniform residual can be compiled. Aggregate constraints and
observations cannot be compiled into a policy. Unbound snapshots require the
explicit `allow_synthetic=True` testing option. Detached storage is not
attached to a running CFR solver. Live propagation and integration with #789
require separate validation.

`NativeLockStore.apply_batch([(selection, policy), ...])` resolves every
request against the full snapshot and publishes the combined detached writes
in one transaction. Identical writes coalesce. Conflicting writes, stale
snapshots and cancellation leave the batch unpublished. The receipt includes
sorted request and policy identities for deterministic replay. Counts refer
to newly changed slots, so replay can report zero changes. Batch receipts use
`pe-runout-lock-batch/v1` and do not establish live CFR enforcement.

The audit manifest records separate request, resolution, tree, strategy and
baseline identities. Reach is reported only for supplied weights, and
unrepresented runouts retain unknown reach. A whole-bucket opt-in reports
additional legal coverage and refuses buckets containing blocked members.

Run the CTest targets `pe_ordered_river_manifest` and
`pe_ordered_river_native` after building the shared solver library. The native
target is registered for shared-library builds. The extended synthetic pytest
suite accepts `POKER_EVAL_SOLVER_LIBRARY` and `PE_WAVE2_LIBRARY` pointing to
that library.

For selective acceptance, set `Selection.accepted_buckets` to the exact
bucket IDs approved for expansion. Every colliding bucket must be accepted.
The existing `whole_buckets=True` accepts all colliding buckets. Neither
option permits blocked cards. Unknown bucket IDs are rejected.

The dry run reports additional rows, blocked rows and supplied mass per
colliding bucket. Its `detached_native_preview` lists free combo columns and
identifies shared slots occurring at unselected public decisions. A shared
slot can still make a selection ineligible for native compilation.

The compact audit retains the mass scope, per-bucket collision details and
detached-native preview. An ineligible preview cannot be paired with a receipt
claiming applied locks. Receipt counts must fit the selected infosets and their
combo capacities. Pass `policy_digest` to `audit_manifest` to compare the
receipt against a separately pinned explicit policy digest. Receipts also
require a valid digest, policy identity, supported backend and revision.
The audit also rejects duplicate public occurrences and inconsistent native
slot identities, even when the supplied row digest has been recomputed.
Run the focused checks with
`python3 -m unittest tests.test_runout_audit_preview tests.test_wave2_runout_manifest`.

Port binding resolves the reachable states once per distinct ordered history
within a snapshot build. Multiple runout projections sharing that history reuse
the result. The cache is discarded after the build. The focused selector test
compares batched and individual bindings through a chance branch.

`verify_native_river_projection` checks a decision's river history, actor,
action order and chip amounts against a pinned native PLO4 river manifest.
Supply the canonical digest of the manifest from its trusted producer and
the native seat order. The manifest contains an unordered board, so bind the
ordered turn/river and preceding streets with `snapshot_from_port` as well.
The native manifest contains range hashes, not combo identities. Combo and
bucket membership still require the port projection. Non-integral chip
amounts remain outside this verifier's supported contract.

For all-ins, use `StackAction` with explicit `stack_before` and
`min_raise_before` in integer chips. The native verifier checks both against
the node, along with the committed amount and the full-raise reopening rule.
Supported descriptors are `all_in_call` and chip-sized `all_in_bet`,
`all_in_raise_to` and `all_in_raise_by` with a reopening suffix. Short
all-ins must use `no_reopen` when the increment is below the minimum raise.
Unbound all-in actions are rejected.

For integer-chip pot sizes that require rounding, use `RoundedAction` with
an explicit positive `rounding_chip`. Pot bets round the fraction of the
pre-action pot down to that increment. Pot `raise_by` sizes use the pot
after calling as the base and round the raise increment down. Ordinary
`Action` sizes remain exact. The native river verifier also requires the
declared increment to match the manifest's `rounding_chip`. Stack caps and
short all-ins require the separate `StackAction` contract.

Pass `native_bindings={state: NativeRiverBinding(manifest, seats, digest)}` to
`snapshot_from_port` to require a binding for every projected state. The
resulting tree identity includes the verified native receipts. Without that
argument the existing port-only binding remains available.

For native holding verification, also provide `ranges` and `combo_indices`
in each `NativeRiverBinding`. Ranges contain both complete seat lists of
`(four_cards, weight)` pairs, including disabled zero-weight hands. The
verifier reproduces the native range hashes and checks each projected combo
against its explicitly named canonical native slot. The tree identity includes
these mappings. A missing, disabled or mismatched slot is refused.
The strategy identity also binds the verified native range hashes. Reweighting
the same holdings preserves the tree identity and invalidates earlier selections
through the strategy identity.

For a native tree using different suits, pass `suit_map` to
`NativeRiverBinding`. It is a four-element tuple of destination suits in
`cdhs` order, mapping port cards to native cards. For example,
`("d", "h", "s", "c")` maps clubs to diamonds. The native ranges and
slot indices remain in native coordinates. The board and each projected
holding are checked with the same bijection before selection. The mapping is
included in the tree identity. No mapping is inferred from board texture.

CTest `test_runout_native_projection` obtains its manifest from the native
tree builder and checks history, action order, sizes and identity mutations.

When `Selection.combo_ids` is supplied, every requested ID must match at
least one compatible decision in the selected runouts, history and actor.
An unmatched ID makes the entire selection abstain, including when other IDs
match. The dry run and audit list the unmatched IDs. Bucket expansion cannot
hide a missing ID, and a batch containing such a request publishes nothing.

`conditional_exposure` in the preview and audit conditions supplied weights on
the requested runouts, actor and exact history, after private blockers. It
reports selected and uncovered observed mass, positive-weight row counts and
per-runout values. Accepted bucket expansion outside that scope is counted
separately. A missing runout has unknown mass, so the conditional fraction is
unavailable until every requested runout has supplied compatible rows and
the observed mass is positive. Even then the fraction describes the supplied
projection only and does not establish full tree coverage.

## Replay a pinned transaction

Pass the saved receipt as `expected_receipt` to `NativeLockStore.apply` or
`apply_batch`. The store resolves and compiles again, then compares the
request, resolved rows, projection weights and explicit policy identities before
publishing any native storage. Batch order may change. The same receipt can be
replayed idempotently. Revision and applied counts are excluded from identity
checks because they depend on the destination store's existing locks.

Receipts made before the projection-weight digest was added cannot be replayed
with this check. Pin the receipt through a trusted channel if authenticity is
required. The digest checks consistency and does not authenticate its author.

## Audit a batch

Use `audit_batch(resolutions, receipt, expected_entries=...)` from
`research.runout_locks.manifest` with the original dry runs and the receipt
from `apply_batch`. Repeated requests are retained in the entry comparison,
while destination slots are counted once. The audit checks source identities,
entry and batch digests, backend capabilities and feasible applied counts.
Pass independently pinned entries to check policy identities and digests.
The compact result can be checked with `verify_manifest`. Applied counts
describe changes in the destination store and may be zero on replay.
