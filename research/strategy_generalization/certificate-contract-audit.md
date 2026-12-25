# Native certificate contract audit

## Coverage

| Consumer or producer | Existing path | Audit result |
|---|---|---|
| `solver_profiles.validate_certificate` | Shared Python reader used by profile rows, policy certification, complete-policy transfer, and fixed-opponent evaluation | Validates schema, certified/converged state, board/tree/ordered ranges/policy hashes, exact BR scope, finite nonnegative NashConv/exploitability/gaps, and internal NashConv relations. Retained as the richer solver-profile contract. |
| `opponent_robustness.verify_native_certificate_documents` | Reads the persisted 24 native documents against the robustness report | Calls the reusable contract and binds tree, board, ordered ranges, policy, verdict and root EV to the Python ledger. The contract now requires the native schema's `br_gap.chips` vector, checks exactly two finite nonnegative seat gaps, verifies their sum against NashConv and verifies each gap against `br_value.chips - policy_value.chips`. |
| `opponent_robustness._persisted_native_ledger` | Regenerates ledger rows from native certificate documents | Uses the same contract with independent Python root EV and current target context. Missing `br_gap` is rejected even when a legacy `best_response_gap` alias is supplied. |
| `verify_native_blocker_certificates.py` (#708) | Verifies blocker profile identities and native/exhaustive values | Separate checker; already has explicit runtime failures after Codacy flagged optimization-sensitive assertions. It was not edited in this follow-up. |
| `tools/pe-plo4-certify.c` | Native certificate producer | Emits `pe-plo4-tree-certification/v1`, including policy value, NashConv, exploitability, convergence, verdict, hashes, and exactness scope. This audit changes no native ABI or solver behavior. |

## Negative regressions

The focused test module copies a real certificate set and mutates one document while retaining its strategy/tree/range hashes:

- NaN hero root EV is rejected.
- A non-certified verdict is rejected.
- A changed NashConv that no longer agrees with exploitability is rejected.
- Missing `br_gap` is rejected, including a fabricated legacy alias.
- Zero NashConv with positive BR gaps and incorrect BR sums are rejected.
- Negative, non-finite, boolean and oversized BR-gap numbers are rejected.
- Incorrect BR vectors and BR/root/gap inconsistencies are rejected.
- Wrong tree, policy, ordered-range identities and non-exact guarantees are rejected.
- Expected root and range vectors must contain exactly two seat values.
- A comparison tolerance above 1e-6 chips is rejected, so an artifact cannot loosen its own checks.
- An empty or truncated ledger, and a published EV matrix that differs from the ledger, are rejected.
- The unmodified 24-certificate set remains accepted.

Commands: `rtk pytest -q tests/test_native_certificate_contract_audit.py`, `rtk env PYTHONOPTIMIZE=1 pytest -q tests/test_native_certificate_contract_audit.py`, and `rtk env PYTHONOPTIMIZE=2 pytest -q tests/test_native_certificate_contract_audit.py`.

All three runs pass 31 tests. The optimized pytest runs warn that bare `assert` statements in the test harness are disabled by Python optimization; mutation checks use `pytest.raises` and still execute. The published 24 certificates already contain the correct `br_gap` field and remain valid, so no numerical result or certificate bytes change.

Scope remains bounded to the declared certificate schema and current research consumers. It does not validate an external signature or authenticate artifact origin.

## Reference profile caveat

`target_solver`, and the opponent models built from it (`target_solver_seat*`,
`solver_passive_p_*`), are the frozen output of the native PLO4 river solver for
`plo4-solver-two-raise-1`. Its certified NashConv is 11.98 chips in a 52-chip
pot: it is not an equilibrium. The native certificates measure exact best
responses; their `guarantee: nash` and `converged` fields do not mean that this
profile converged. Comparisons with it describe that frozen profile only and
support no equilibrium, GTO or solver-quality claim.
