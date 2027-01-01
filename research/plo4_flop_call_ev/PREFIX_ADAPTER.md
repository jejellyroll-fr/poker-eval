# Closing PLO4 prefix replay

This offline example connects a synthetic decision prefix to the existing
issue #659 evaluator. It is a proposed consumer-neutral contract for
[FPDB #1282](https://github.com/jejellyroll-fr/fpdb-3/issues/1282).
The adapter also accepts the pinned synthetic export from
[FPDB #2031](https://github.com/jejellyroll-fr/fpdb-3/pull/2031), merged at
`ac0f13ddcd6bd008ab1e522f4774df8dd1ed3b4b`. Its original bytes and
manifest are in `tests/fixtures/closing_plo4_fpdb_1282`. The projected
prefix matches FPDB's projection at
`fe2a1887d0786b7cd20489313eeb75aed36e6be1` from PR #2083.

## Replay

From the repository root, build the existing CLI and use a fresh output directory.

```sh
cmake -S . -B /tmp/poker-prefix-build -DBUILD_TESTS=OFF -DBUILD_EXAMPLES=OFF
cmake --build /tmp/poker-prefix-build --target pe-plo4-flop-call-ev
python3 -m research.plo4_flop_call_ev.prefix_adapter \
  --prefix tests/fixtures/closing_plo4_prefix_v1/prefix_folded.json \
  --model tests/fixtures/closing_plo4_prefix_v1/model_row1.json \
  --evaluator /tmp/poker-prefix-build/tools/pe-plo4-flop-call-ev \
  --output-dir /tmp/poker-prefix-row1
```

The output contains the unchanged evaluator JSON schema in result.json and
the separate binding and coverage in trace.json. An adapter refusal writes
only trace.json and exits with status 2. Existing output files are never
overwritten. An evaluator refusal may also include its original result.
The evaluator computes conditional action EV, with folding valued at zero.
It supplies no policy certification, exploitability, solve time or Trainer tree.

Regenerate the synthetic files into a separate directory and compare them
with tests/fixtures/closing_plo4_prefix_v1.

```sh
python3 -m research.plo4_flop_call_ev.synthetic_prefix --output-dir /tmp/poker-prefix-fixtures
PE_PLO4_FLOP_CALL_EV=/tmp/poker-prefix-build/tools/pe-plo4-flop-call-ev \
  python3 -m unittest discover -s tests -p test_closing_plo4_prefix_adapter.py -v
```

## Contract

The prefix schema is closing-plo4-prefix/v1. Seat identifiers are local
aliases in postflop action order. The actor is identified separately. Only
the flop and the actor's four cards are disclosed. The local decision key
is opaque and must not contain a raw hand identifier or a player name.

All amounts are nonnegative rational strings in BB. Each street has its own
zero-based action index. added is the incremental payment and to is the
seat's cumulative contribution on that street. prior is the preflop total.
street is the flop total. total includes both streets. remaining is the
starting stack less total. The gross pot includes folded contributions and
excludes future rake. This restricted example supports three starting seats,
one board, and equal live commitments after a full closing call. It replays
the preflop payments and flop actions, including turn order and outstanding
responses. It does not import a tracker or infer private cards.

The separate closing-plo4-model/v1 file binds the canonical prefix SHA-256,
units, revision, explicit at-node posterior, high-only payoff, rake fraction
and cap, and weighted joint holdings. Joint holdings follow the trace's
eligible seat order, actor first, followed by folded seats. The actor's
holding must match the prefix. A zero rake cap means uncapped. No observed
rake, winnings, later board or exposed opponent cards are model inputs.
The CLI example accepts at most 48 explicit joint deals. The digest is
SHA-256 of ASCII JSON with sorted keys and compact separators.

## Rejection matrix

| Condition | Reason |
| --- | --- |
| Unsupported prefix schema | unsupported_prefix_schema |
| Another seat still has to respond | pending_response |
| A live opponent retains chips for a raise | live_raise |
| Unequal eligible pots | unequal_eligible_pots |
| Multiple boards | multiple_boards |
| Raise-to used as an increment | amount_to_mismatch or preflop_amount_mismatch |
| Changed folded contribution | street_contribution_mismatch or total_contribution_mismatch |
| Changed prefix or stale model | prefix_digest_mismatch |
| Unknown conditioning or payoff | missing_conditioning or unknown_payoff |
| Incompatible units or conflicting cards | incompatible_units or illegal_card_collision |

The folded examples use the two #659 joint distributions with identical
card marginals. Their independently enumerated EVs are -29/333 BB and
338/1665 BB. The separate three-live control is -12028/1665 BB. Tests also
change the actor's eventual response and future disclosures without changing
the prefix or result. The FPDB synthetic export is verified against the
producer manifest. The prefix digest is
`926d6cdfdef1915094aae853d82f0abba99239d4b853ee8b82c7524ac6223b65`.

## Replay the FPDB synthetic export

```sh
python3 -m research.plo4_flop_call_ev.fpdb_prefix \
  --export tests/fixtures/closing_plo4_fpdb_1282/export.json \
  --decision-id 2a1e0810761f26d0eee5e23c0d0a5a65655c4c48f0d86ae80d14a57e0df3a66c \
  --output /tmp/closing-prefix-fpdb.json
python3 -m research.plo4_flop_call_ev.prefix_adapter \
  --prefix /tmp/closing-prefix-fpdb.json \
  --model tests/fixtures/closing_plo4_fpdb_1282/strong.json \
  --evaluator /tmp/poker-prefix-build/tools/pe-plo4-flop-call-ev \
  --output-dir /tmp/closing-prefix-fpdb-result
```

The separately supplied synthetic strong and weak opponent models give
−52109/6660 BB and 9959/111 BB respectively with zero rake. These are
conditional model results. The producer does not supply opponent holdings
or a model. The two original #659 scenarios above retain their own hero
cards, rake and EVs. The adapter checks the action sequence, blind amounts,
seat contributions, pending responses and call price before evaluation.

```sh
PE_PLO4_FLOP_CALL_EV=/tmp/poker-prefix-build/tools/pe-plo4-flop-call-ev \
  python3 -m unittest discover -s tests -p test_fpdb_closing_prefix.py -v
```
