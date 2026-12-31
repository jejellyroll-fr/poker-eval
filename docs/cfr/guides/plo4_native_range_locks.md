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
range locks on the fixed-bet river game only. Partial-hand locks, ordered
runouts, multi-size trees and the Studio scenario bridge remain outstanding.

Run the bounded native regression with

```sh
cmake --build BUILD_DIR --target test_plo4_certification
ctest --test-dir BUILD_DIR -R '^test_plo4_certification$' --output-on-failure
```

The test checks invalid inputs, the exported 38/62 and pure policies, and
independent unrestricted evaluation of the exported strategy.
