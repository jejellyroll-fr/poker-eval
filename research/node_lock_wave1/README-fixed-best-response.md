# Best response with fixed private-combo policies

`pe_best_response_vector_fixed` takes a deterministic callback identifying
which responder combos must follow `game->strategy`. All other players
follow the supplied strategy at every decision. The remaining responder
combos are optimized. Return values 0 and 1 mean free and fixed respectively,
and a negative value rejects the measurement. Fixed distributions must be
complete, finite and normalized. Repeated occurrences of the same infoset
must agree. Response grouping is unsupported for this API.

The result is a constrained response value. Call the ordinary
`pe_best_response_vector` separately to measure the unrestricted response.
Neither value alone certifies an equilibrium.

`test_multistreet_lock_vector` checks a mixed fixed/free combo control and
invalid inputs. `test_plo4_weighted_native_solve` compares both responses
against an independent recursive evaluator on the restricted weighted
PLO4 game. The opponent is uniform and fixed throughout. OOP follows
action 0 outside the target river, and one target combo is fixed to a
mixed policy. The remaining target combos can respond freely.

```sh
cmake --build BUILD_DIR --target test_multistreet_lock_vector test_plo4_weighted_native_solve
ctest --test-dir BUILD_DIR -R '^(test_multistreet_lock_vector|test_plo4_weighted_native_solve)$' --output-on-failure
```

This control uses restricted public cards and actions. Full-deck equilibrium
and other solver backends remain outside the certificate.
