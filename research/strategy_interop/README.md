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

## Independently derived Kuhn equilibrium round-trip

`fixtures/kuhn_equilibrium_v1.jsonl` is the canonical behavioral equilibrium
of two-player Kuhn poker. The probabilities were derived from the game's
equilibrium constraints independently of the certificate runner. It is a
public synthetic fixture, not a vendor export. Certifying it exercises the
neutral row interchange against a matched two-player zero-sum poker game and
must report NashConv zero within floating-point tolerance:

```sh
research/strategy_interop/run.sh create-manifest \
  --game kuhn_poker \
  --rows /workspace/research/strategy_interop/fixtures/kuhn_equilibrium_v1.jsonl \
  --output /output/kuhn-equilibrium/manifest.json \
  --strategy-name kuhn-equilibrium-v1 \
  --source-name poker-eval-public-synthetic-equilibrium \
  --source-version "Kuhn 3-card exact equilibrium" \
  --provenance independently-derived-public-fixture \
  --redistribution-permission repository-owned \
  --averaging-semantics exact-behavioral-equilibrium \
  --units kuhn-chip \
  --rake-policy none

research/strategy_interop/run.sh certify \
  --manifest /output/kuhn-equilibrium/manifest.json \
  --output /output/kuhn-equilibrium/certificate.json
```

The emitted certificate is bound to the exact Kuhn tree and row-stream hashes.
It records expected returns, both unilateral deviation gains, NashConv,
normalization tolerance, quantization bound, and the guarantee's finite-game
scope. This is a format/certifier cross-check, not evidence about a commercial
solver or a PLO betting tree.

## Scope

This tranche supports neutral OpenSpiel table exports and the committed public
synthetic Kuhn fixtures. For the existing Monker reader, callers can use
`pe_monker_strategy_vector_game_init_strict` to attach imported probabilities
to a caller-supplied vector game and measure it with
`pe_exploitability_vector`; the strict callback fails on any all-zero archived
row instead of treating it as imported uniform play. The OpenSpiel CLI does
not yet translate arbitrary Monker betting trees/ranges into that vector game.
Protected exports and unsupported formats are not decoded. No production
dependency is added.
