# Native certificate contract audit

## Coverage

| Consumer or producer | Existing path | Audit result |
|---|---|---|
| `solver_profiles.validate_certificate` | Shared Python reader used by profile rows, policy certification, complete-policy transfer, and fixed-opponent evaluation | Validates schema, certified/converged state, board/tree/ordered ranges/policy hashes, exact BR scope, finite nonnegative NashConv/exploitability/gaps, and internal NashConv relations. Retained as the richer solver-profile contract. |
| `opponent_robustness.verify_native_certificate_documents` | Reads the persisted 24 native documents against the robustness report | Previously checked verdict, convergence, policy hash and root EV only; did not reject non-finite root values or validate NashConv/exploitability. Now calls the reusable contract and binds tree, board, ranges, policy, verdict and finite economic evidence. |
| `opponent_robustness._persisted_native_ledger` | Regenerates ledger rows from native certificate documents | Previously repeated partial identity checks. Now uses the same contract with independent Python root EV and current target context. |
| `verify_native_blocker_certificates.py` (#708) | Verifies blocker profile identities and native/exhaustive values | Separate checker; already has explicit runtime failures after Codacy flagged optimization-sensitive assertions. It was not edited in this follow-up. |
| `tools/pe-plo4-certify.c` | Native certificate producer | Emits `pe-plo4-tree-certification/v1`, including policy value, NashConv, exploitability, convergence, verdict, hashes, and exactness scope. This audit changes no native ABI or solver behavior. |

## Negative regressions

The focused test module copies a real certificate set and mutates one document while retaining its strategy/tree/range hashes:

- NaN hero root EV is rejected.
- A non-certified verdict is rejected.
- A changed NashConv that no longer agrees with exploitability is rejected.
- The unmodified 24-certificate set remains accepted.

Command: `rtk pytest -q tests/test_native_certificate_contract_audit.py`.

Scope remains bounded to the declared certificate schema and current research consumers. It does not validate an external signature or authenticate artifact origin.
