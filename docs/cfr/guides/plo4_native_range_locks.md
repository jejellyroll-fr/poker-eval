# Native PLO4 range locks

The fixed-bet river certification adapter supports a fresh solve with explicit
range locks through `pe_plo4_cert_solve_locked_ranges`. Each lock names one
of the four infoset keys and supplies both action probabilities for every
hand in that actor's declared range. Keys encode `2 * actor + facing_bet`.
The action ordering follows the fixed-bet certification adapter. The caller
must preserve the board, range order, action identities and units when
reopening a scenario.

The call requires F64 storage. It validates dimensions, duplicate keys and
probability mass before running the native solver. Other infosets remain
free. The optional synchronous callback exports the resulting policy, including
the explicit lock on hands with zero average reach. Callback buffers are
borrowed and must be copied before returning. Publish an artifact only after
the call succeeds.

The reported best-response gaps are unrestricted. A locked policy can have a
large unrestricted gap even when the constrained problem has converged.
This API does not calculate a constrained best response. It supports complete
range locks on the fixed-bet river game only. The separate
`pe_plo4_cert_solve_locked_combos` entry point also supports selected hands.
Supply -1 for both action entries of each free hand. At least one hand per
lock must be selected. Free hands continue to receive regret updates, while
selected hands retain their explicit policies even at zero reach.
Ordered runouts and multi-size native trees remain outstanding.

Run the bounded native regression with

```sh
cmake --build BUILD_DIR --target test_plo4_certification
ctest --test-dir BUILD_DIR -R '^test_plo4_certification$' --output-on-failure
```

The test checks invalid inputs, the exported 38/62 and pure policies, and
independent unrestricted evaluation of the exported strategy.

## Studio fixed-bet river bridge

Build `pe-plo4-lock-solve`, then open **Native fixed-bet river** from the
PLO4 Studio lock study. Load a synthetic configuration with schema
`pe-studio-plo4-native-config/v1`. It contains `board`, two ordered `ranges`
of `{hand, weight}` rows, `pot`, `stack`, `bet`, `big_blind`, `iterations`,
`source_commit`, and the absolute `binary` path and `binary_sha256`. The
bridge accepts up to 64 combos per seat and 10,000 iterations. It uses equal
prior investments of half the pot, zero rake and P0 first to act.

Run the baseline, select an infoset, preview the ordered range and enter one
action-zero probability per hand. Action zero is check at an open node and
fold at a facing node. The complement is bet or call. Every hand in that
range is explicitly locked unless marked free with `-`. Add or replace the lock, then select another
infoset to add a further lock. Remove the selected infoset's lock or clear all
pending locks before re-solving. Up to four distinct infosets can be locked
in one solve. The native solver exports the resulting policy,
and the independent evaluator checks its unrestricted NashConv and reports
policy values. The displayed metric does not certify constrained convergence.
Save and reopen hash-bound scenarios against the same baseline and binary.
Cancellation discards the subprocess result.

The bridge is separate from the restricted multi-street runout study. It
does not map that study's policies to this different game or provide a
flop-root native solve. The binary hash binds the
executable file; `source_commit` is a caller-declared revision.

The same workflow is available offline through `tools/studio_plo4_native.py`
with `baseline CONFIG OUTPUT`, `scenario CONFIG BASELINE LOCK OUTPUT`, and
`resolve CONFIG BASELINE SCENARIO OUTPUT`. The lock file contains `key` and
`action0`, or an array of such objects with distinct keys. Use JSON null for
free hands. Outputs never
overwrite different existing artifacts.

```sh
cmake --build BUILD_DIR --target pe-plo4-lock-solve
ctest --test-dir BUILD_DIR -R '^studio_plo4_native$' --output-on-failure
```
