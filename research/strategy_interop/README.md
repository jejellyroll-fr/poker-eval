# Neutral strategy interchange and exact certification

## Independent checks for frozen neural policies

The optional `verify_neural_policies.py` adapter checks the JSON policy exports
from the neural research runners against a versioned fixture. It requires the
matching fixture hash in each source report, complete information-state
coverage and legal normalized actions. It converts the behavior policy into
realization plans and compares independent sequence-form best-response LPs
with OpenSpiel's exact best response. A disagreement above `1e-6` fails the
check. Node and flow-matrix limits bound the work.

```sh
python research/strategy_interop/verify_neural_policies.py \
  --fixture research/fixtures/leduc_poker_v1.json \
  --artifact /tmp/nfsp-run --artifact /tmp/sd-cfr-run \
  --output /tmp/frozen-comparison.json
python -m unittest research.strategy_interop.test_verify_neural_policies
```

Each artifact directory must contain `report.json` and `policy.json`. The
comparison records source hashes, seed, configuration, available costs and
the independently computed endpoint quality. Different budgets remain
visible and do not support a time-to-target ranking. This adapter does not
certify generalization to unseen boards. Weighted NLHE turn and river manifests
from the sequence-form corpus can be checked when the installed OpenSpiel
build includes `universal_poker` and the policy covers that exact game. The
PLO showdown fixtures require their separate evaluator and are unsupported
here. The standard local OpenSpiel build used for the sample below lacks
`universal_poker`, so weighted NLHE remains unverified in this environment.

The [local comparison](neural-comparison-20261231.json) contains three seeds
per method on Kuhn and Leduc. Each game was trained separately. The median
exact exploitabilities were 0.137486 and 0.302966 on Kuhn for NFSP and Single
Deep CFR respectively, and 2.105697 and 2.112051 on Leduc. Both best-response
implementations agreed within `1e-6`. NFSP used 10,000 episodes and Single
Deep CFR used 50 iterations with 20 traversals per player. These budgets
cannot establish a time-to-target ranking or held-out board performance.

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

## Frozen neural policy verification

`verify_neural_policies.py` compares each complete frozen policy with an
independent sequence-form LP and OpenSpiel Python best responses. It checks
fixture hashes, legal actions and probability mass. For weighted NLHE, build
the ACPC-enabled native module with the local research dependencies.

```sh
PYTHON_EXECUTABLE="$(command -v python3)" sh research/sequence_form/build_open_spiel_acpc.sh /tmp/open-spiel-acpc
PYTHONPATH=/tmp/open-spiel-acpc/python python3 research/strategy_interop/verify_neural_policies.py \
  --fixture research/sequence_form/fixtures/weighted_nlhe_river_v1.json \
  --artifact /tmp/nfsp-nlhe --artifact /tmp/sd-cfr-nlhe --output /tmp/nlhe-comparison.json
```

The ACPC build script pins and checks the OpenSpiel source archive. Positive
chance outcomes are cached by history to avoid repeatedly expanding zero-mass
outcomes. On the weighted river smoke runs, NFSP (100 episodes) and Single
Deep CFR (3 iterations) yielded exploitabilities 4.929788 and 4.476787
respectively. Both matched the independent LP within 1e-6. Budgets differ and
the fixture is tiny, so these values cannot rank the methods or establish
held-out generalization. The stock Docker image lacks ACPC support.

## Held-out neural transfer

`evaluate_neural_transfer.py` restores a frozen NFSP or Single Deep CFR
checkpoint, checks its source export, and evaluates it on a different board
without further training. The two synthetic river fixtures retain the training
hands or use entirely different hands. Betting rules and observation dimensions
must match. Each target exports a complete policy and records exact best
responses, network forward time, policy export time and memory. The source
report supplies training cost, samples and checkpoint size. The native ACPC
build described in `research/nfsp/README.md` is required.

From the repository root, with the research Python environment activated, use
an empty output directory per run. Set `PYTHONPATH` to the ACPC module directory.

```sh
f=research/sequence_form/fixtures
for seed in 1 2 3; do
  python research/nfsp/reproduce.py --fixture "$f/weighted_nlhe_river_v1.json" \
    --episodes 3000 --batch-size 8 --learn-every 8 --hidden-size 16 \
    --buffer-capacity 10000 --seed "$seed" --output "/tmp/nfsp-train-$seed"
  python research/strategy_interop/evaluate_neural_transfer.py \
    --artifact "/tmp/nfsp-train-$seed" --source-fixture "$f/weighted_nlhe_river_v1.json" \
    --target-fixture "$f/weighted_nlhe_river_heldout_board_v1.json" \
    --target-fixture "$f/weighted_nlhe_river_heldout_ranges_v1.json" \
    --output "/tmp/nfsp-transfer-$seed"
done
python research/strategy_interop/summarize_neural_transfer.py \
  --summary /tmp/nfsp-transfer-1/summary.json --summary /tmp/nfsp-transfer-2/summary.json \
  --summary /tmp/nfsp-transfer-3/summary.json --output /tmp/nfsp-summary.json
```

For Single Deep CFR, substitute `research/sd_cfr/reproduce.py` with
`--iterations 30 --traversals 10 --train-steps 2 --batch-size 8 --hidden-size 16
--memory-capacity 10000`, and use separate output directories. Both sets of
three-seed results are in `results/heldout_nlhe_*_v1.json`. The independent
sequence-form LP agreed with OpenSpiel best responses on all 12 target exports
to within 1e-6. Reported standard deviations describe training-seed variation
on these fixtures. They do not quantify uncertainty over real boards.

The production decision for both methods is **no-go**. The fixtures have very
small ranges, the budgets differ, and only one held-out board is represented.
The results establish the evaluation path. Scaling requires broader board and
range splits, comparable compute budgets and tractable PLO validation. CPU
memory was dominated in part by OpenSpiel's native chance-outcome enumeration.
