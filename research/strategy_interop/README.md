# Neutral strategy interchange and exact certification

This optional runner defines `poker-eval-strategy/v1`: a game/provenance
manifest and a streamed JSONL policy table. Each row is keyed by player and
the exact OpenSpiel information-state string, and includes every legal action
ID with its probability. The manifest binds the strategy rows to an exact
finite game tree hash, seat/action identity, units, rake policy, averaging
semantics, quantization metadata, source provenance, and redistribution
permission.

The importer rejects duplicate or missing rows, unknown information states,
wrong action support, non-finite probabilities, incomplete normalization,
tree/game mismatches, and changed row-stream hashes. It never fills absent
rows with a uniform policy. Certification calls OpenSpiel's independent exact
NashConv/best-response implementation on the loaded game. A quantized policy
is certified as serialized; the declared maximum row error is reported
separately and is not folded into the exact NashConv.

## Public synthetic Kuhn fixture

Create a portable bundle from the included uniform Kuhn policy:

```sh
research/strategy_interop/run.sh create-manifest \
  --game kuhn_poker \
  --rows /workspace/research/strategy_interop/fixtures/kuhn_uniform_v1.jsonl \
  --output /output/kuhn-uniform/manifest.json \
  --strategy-name kuhn-uniform-v1 \
  --source-name poker-eval-synthetic-fixture \
  --provenance repository-fixture \
  --redistribution-permission repository-owned \
  --averaging-semantics behavioral-policy-uniform-per-information-set \
  --units kuhn-chip \
  --rake-policy none

research/strategy_interop/run.sh certify \
  --manifest /output/kuhn-uniform/manifest.json \
  --output /output/kuhn-uniform/certificate.json
```

The manifest command copies the streamed rows beside the manifest and records
their hash. The certificate reports expected returns, NashConv, each seat's
deviation gain, exploitability, tree/strategy hashes, coverage, exact scope,
and evaluation time.

## Scope

This tranche supports neutral OpenSpiel table exports and the committed public
synthetic Kuhn fixture. The existing Monker reader/view remains the source of
Monker data; a complete exact-game adapter from Monker trees/ranges into the
independent original-game evaluator is still required before Monker files can
receive this certificate. Protected exports and unsupported formats are not
decoded. The tool adds no production dependency and lives under `research/`.
