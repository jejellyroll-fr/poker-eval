# External strategy certification

The Monker archive reader, strategy view, vector-game adapter, and vector
best-response evaluator are separate hexagonal adapters. To measure an
imported Monker strategy, the caller supplies the exact game vector (tree,
chance, ranges, compatibility, and terminal values), opens the archive against
its tree/classes, then initializes the strict view:

```c
pe_monker_strategy_game_t imported;
pe_best_response_vector_config_t config =
    pe_best_response_vector_config_default();
pe_exploitability_vector_result_t result;

if (pe_monker_strategy_vector_game_init_strict(
        &imported, &game.vector, strategy, decode_combo, decode_user) !=
    PE_MONKER_OK) {
    /* The game/tree/class/action binding did not validate. */
}
if (pe_exploitability_vector(&imported.game, &config, &result) !=
    PE_SOLVER_OK || !result.converged) {
    /* Do not publish an exact certificate. */
}
```

The compatibility initializer `pe_monker_strategy_vector_game_init` retains
the historical uniform behavior for absent rows (all steps zero, stored bytes
all 156; all-zero stored bytes 0/0 are a specified 50/50 row for two actions).
The strict initializer is intended for certification: a queried absent row,
invalid byte or malformed step sum makes the strategy callback fail, so an
exact measurement cannot silently certify the fallback. Stored rows decode as
signed half-point bytes in reverse child order (decoder version 2; check
`pe_monker_strategy_decoder_version()`). Strict lanes require `.mkr` metadata
version 20109 and tree signatures 33487/33488; stale or unknown versions,
missing provenance `decoder_version: 2`, and artifacts derived with the old
unsigned/256 decoder must be rejected and recomputed. The caller must also
ensure the supplied vector game's tree, board, ranges, action sizing, payoff
units, and rake match the imported strategy; the `.tree` archive alone does
not carry the board or showdown semantics.

For portable small-game and public OpenSpiel exports, use the versioned neutral
bundle in [`research/strategy_interop/`](../../research/strategy_interop/README.md).
It hashes the exact game tree and row stream and performs an independent exact
NashConv computation. A parser without an explicit legal export/API remains
unsupported; encrypted or protected files are not decoded.
