# Stored lock legality during full-vector traversal

An adapter can set `pe_vector_game_t.locked_action_legal` to validate each
positive-probability action against the current state, actor and private combo.
The full-vector training traversal rejects the lock if the callback returns
anything other than 1. This also covers raw storage writes and restored locks
when they are visited. Zero-probability actions do not require a legality
decision. Adapters must explicitly account for unavailable combo placeholders.

The checked setter remains available for validation before history is reset.
The new callback is optional and does not change existing adapters. It does
not certify legality for adapters that leave it unset, validate unvisited
nodes, or replace checkpoint identity checks. Best-response traversal is
outside this control.

Run the synthetic two-combo regression with

```sh
cmake --build BUILD_DIR --target test_multistreet_lock_vector
ctest --test-dir BUILD_DIR -R '^test_multistreet_lock_vector$' --output-on-failure
```

The test exercises illegal and unknown actions, an allowed zero-probability
action and a fully legal policy. This is a bounded traversal control for #789.
