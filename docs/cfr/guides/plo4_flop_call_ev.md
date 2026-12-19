# PLO4 Closing Flop Call EV Reference (issue #659)

This guide documents the bounded exact reference for one closing call/fold
decision on a PLO4 high flop: two or three live seats, at most one folded
range and one eligible pot. Both branches end strategic play. It is a local
calculation over the supplied conditional holdings, weights and rake. It is
not strategy certification (#347), exploitability or solve time (#284), and
those fields stay separate and null in the JSON report.

## Contract

Header: `include/poker_eval/solver/pe_plo4_flop_call_ev.h`.
Source: `src/solver/domain/plo4_flop_call_ev.c`.
CLI: `pe-plo4-flop-call-ev` (`tools/pe_plo4_flop_call_ev.c`).

A request records:

- the flop board (three cards), optional known dead cards, and the live seat
  count (two or three);
- the acting seat and the complete legal action vocabulary, validated with
  the #455 canonical action rules (only a closing `call`/`all_in_call` plus
  `fold` pair is accepted; any extra action or `further_action` rejects);
- total contributions for each seat, gross pot, units (`big_blind`, reporting
  in BB), and rake fraction and cap;
- the conditioning mode. `unknown` is rejected and never treated as a
  verified uniform distribution; `at_node_posterior`, `fixed_known` and a
  clearly labelled `explicit_uniform_control` are recorded;
- conditional holdings either as factorised weighted four-card combo ranges
  per seat or as explicit weighted complete joint deals.

Rejections return a stable status code and reason: unknown payoff, unknown
conditioning, further action, unsupported side pot (unequal live
contributions after the call), known/ranged card conflicts, non-finite or
negative weights, zero compatible mass, invalid board and budget overflow.
Every legal joint deal rejects collisions with the board, dead cards and other
hands. The remaining joint weight sum is the compatible mass; weights are
normalised once globally.

## Folded holding marginalisation

The folded holding is removed from the deck before the two remaining board
cards are enumerated. Its chips stay in the pot and its hand never wins.
The calculation averages over the joint folded distribution before comparing
the actions; it never optimises separately against a hidden folded combo.
The approximation is not silently substituted for missing data.

The issue's two folded-BB rows have identical per-card folded marginals
(`1/2` on the same eight cards, zero elsewhere) but different joint
distributions:

| Folded BB combos | BTN wins per combo out of 666 | BTN equity | Call minus fold, BB |
|---|---:|---:|---:|
| `7cJc8sAs`, `QdAd5c9c` | 102, 106 | 208/1332 = 52/333 | -29/333 |
| `QdAd9cJc`, `5c7c8sAs` | 124, 87 | 211/1332 | +338/1665 |

With only the two active pockets fixed and no folded seat, the board count is
C(41,2) = 820 and BTN has 131 wins and 0 ties.

With the third live seat (BB calls with `7cJc8sAs`; pot 129.8, call 20.2, net
pot after calling 149), the 666 boards split as 35 BTN-only wins, 559 SB-only
wins, 26 BB-only wins and 46 BTN/BB splits. BTN share is 29/333 and seat
shares sum to one.

## Output

For each legal complete joint deal the result keeps exact raw counts by winner
mask over the live seats. The normalized report carries:

- compatible mass, legal joint deal count, boards per deal and boards
  enumerated, and a coverage flag;
- weighted board-equivalent outcome counts and outcome shares;
- per-seat equity and actor equity, call price, gross pot, capped rake, net
  pot, break-even equity, incremental call EV in chips and BB;
- conditional action EVs aligned with the canonical legal action order
  (fold is zero; call is the delta versus folding);
- the recorded conditioning, actor, actions, contributions, pot, units, rake
  and dead cards, plus optional complete #455 context copy.

The CLI JSON schema is `pe-plo4-flop-call-ev/v1` with
`evidence_kind: "local_flop_call_ev_reference"`. `strategy_certification`,
`exploitability` and `solve_time` are explicitly `null`. Rejected requests
emit `status`, `abstention_reason` and `local_result: null`.

## Fixture and independent evidence path

Versioned fixture: `tests/fixtures/plo4_flop_call_ev_v1.json`.
Digest: `tests/fixtures/plo4_flop_call_ev_v1.sha256`
(`db1b4a510bedea0abbccab5024c1951396ff691da20b521863639e2e3888a39d`).

The fixture keeps conditional holdings, weights and rake in separate blocks.
It is synthetic and redistributable; no observed player data is required. Its
inputs align with the anonymised closing-decision prefix from
`jejellyroll-fr/fpdb-3#1282`: board, actor, live/folded seats, contributions,
pot, legal actions, conditional holdings, weights and rake are separate.
Scenarios cover both folded rows, the explicit joint-deals form, three live
seats, the two-live 820-board control, blocked folded combos, rescaled
weights, a known dead-card control and rejection cases (further action,
unknown payoff, unknown conditioning, side pot, board conflict).

The independent standard-library rational oracle is
`research/plo4_flop_call_ev/oracle.py`. It does not import or link this
library and is intended to be runnable by `jejellyroll-fr/poker-claims-lab#51`
without building poker-eval:

```
python3 research/plo4_flop_call_ev/oracle.py \
    --fixture tests/fixtures/plo4_flop_call_ev_v1.json
```

## CI commands

```
cmake --preset default -DBUILD_EXAMPLES=OFF -DBUILD_BINDINGS=OFF \
    -DBUILD_GPU=OFF -DENABLE_LTO=OFF
cmake --build build/default --target test_plo4_flop_call_ev pe-plo4-flop-call-ev
ctest --test-dir build/default \
    -R "^(test_plo4_flop_call_ev|pe_plo4_flop_call_ev_oracle)$" --output-on-failure
```

`test_plo4_flop_call_ev` checks the C contract, goldens, permutations,
controls and rejections. `pe_plo4_flop_call_ev_oracle` checks the fixture
digest, recomputes rational goldens with the independent Python oracle, and
compares every accepted scenario and rejection against the CLI output.

## Scope limits

- One decision per information set; no full-tree traversal or CFR solve.
- PLO4 high only, flop boards only, high-only showdown with split pots; no
  low hands, multiple boards or side pots.
- At most three live seats, at most one folded range and one eligible pot.
- No accelerated path is added here. A later optimisation may use #358 only
  after matching this exact reference.
