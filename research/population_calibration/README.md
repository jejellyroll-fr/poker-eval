# Aggregate population observations (#460)

`observation.schema.json` defines the external-input-neutral
`pe-population-observations/v1` format. A record describes one complete
decision context and its legal action descriptors, opportunity denominator,
and observed counts. Dataset metadata carries the source reference, sampling
window, private-card visibility, showdown selection, censoring statement, and
the declared marginal-interval / symmetric-prior configuration.

Validate the checked-in synthetic example or another manifest with:

```bash
cmake -S . -B build -DBUILD_TESTS=OFF -DBUILD_EXAMPLES=OFF -DBUILD_BINDINGS=OFF
cmake --build build --target pe-population-calibrate --parallel
python3 research/population_calibration/validate_observations.py \
  --normalized-tsv /tmp/population-counts.tsv
build/tools/pe-population-calibrate /tmp/population-counts.tsv
```

The validator rejects malformed or duplicate context identities, unsupported
variants, inconsistent action/count vocabularies, counts above opportunities,
invalid source hashes and uncertain selection metadata. Context hashes are
recomputed as SHA-256 over canonical JSON for the context object. They bind the
declared bytes; they do not prove the observation source is truthful.

The fixture has two synthetic contexts. In its first, two different
hand-class-conditional policies produce the same 50/50 aggregate fold/limp
frequency. The witness validator verifies the distributions and proves that
the aggregate data do not identify a unique hand-conditional policy. The
second context has unobserved opportunities, making its coverage lower than
one. No population result is implied.

The Python adapter validates the JSON contract and writes a bounded normalized
TSV. `pe-population-calibrate` consumes that representation and calls
`pe_population_calibrate_frequencies_v1`; the smoothing and confidence
intervals stay in the solver domain.

## Reproducible held-out campaign splits

`campaign.schema.json` defines an offline campaign manifest that references
multiple already validated observation corpora. Each entry must carry a
nonempty group ID and a UTC time window that exactly matches the source corpus
sampling window. The split adapter validates every corpus, hashes the source
manifests, and emits deterministic train/validation assignments:

```bash
python3 research/population_calibration/split_observations.py campaign.json \
  --output split-report.json
```

Use `split_method: "chronological"` to hold out the latest non-overlapping
corpus windows. A group may not cross the train/validation boundary. Use
`split_method: "grouped"` to deterministically hold out whole groups; the
seed and group IDs determine assignment. Both methods require at least one
corpus on each side. The report includes dataset IDs, relative manifest paths,
SHA-256 digests, time bounds, group overlap and whether the split is also
chronologically ordered. These are dataset-level assignments: campaign
authors must define groups that represent independent sampling units and must
not split one source artifact into multiple manifests to bypass the boundary.

Evaluate aggregate frequency predictions on the same deterministic split with
the C-domain calibration and scoring implementation:

```bash
python3 research/population_calibration/evaluate_campaign.py campaign.json \
  --calibrator build/tools/pe-population-calibrate \
  --output build/population-calibration-evaluation.json
```

The evaluation report compares the train-smoothed distribution with a uniform
baseline using held-out multiclass Brier score and log loss, exposes train and
held-out action intervals and coverage, and records unmatched contexts and
their held-out counts. Scores use only observed actions; missing opportunities
are not imputed. The tool has explicit dataset/context/action-row caps. Its
versioned artifact schema is `evaluation-report.schema.json`. Score uncertainty
is not estimated because the aggregated input does not preserve per-session
clusters. This is aggregate prediction evidence, not strategy EV, private-card
inference, population validity, or an equilibrium guarantee.

The split report is an assignment artifact, not a calibration or EV result. It does
not correct selection bias, infer private cards, or establish population,
equilibrium or exploitability claims. The existing JSON validator continues
to reject malformed or duplicate context identities, unsupported variants,
inconsistent action/count vocabularies, counts above opportunities, invalid
source hashes and uncertain selection metadata. Context hashes are recomputed
as SHA-256 over canonical JSON for the context object; they bind declared
bytes, not source truthfulness.

## Finite opponent-model EV campaigns

`robust_campaign.schema.json` accepts one frozen decision context, its ordered
legal actions, and a bounded finite set of fully specified opponent-model
scenarios. Each scenario supplies action EVs, an optional standard error for
every action, a nonnegative weight, and a SHA-256 model reference. The adapter
computes a second scenario digest over the canonical context/action/value
payload so an EV vector cannot drift under a stable model reference. It
rejects mismatched contexts, action sets, partial EV vectors, invalid hashes,
and a zero total model weight before invoking the domain evaluator:

```bash
cmake --build build --target pe-population-robust --parallel
python3 research/population_calibration/robust_campaign.py campaign.json \
  --evaluator build/tools/pe-population-robust \
  --output build/population-robust-report.json
```

`pe_population_robust_evaluate_v1` computes the weighted nominal EV and the
worst uncertainty-adjusted EV for each action, then selects the maximin action
over exactly the supplied finite set. The report schema is
`robust_campaign_report.schema.json`; it records the campaign and scenario
digests, context and legal-action hashes, model hashes, weights, EVs, and
uncertainty coverage.
Missing standard errors leave point estimates unadjusted and are marked in the
report. These inputs are caller-supplied conditional values: this adapter does
not estimate them from aggregate observations or certify a poker best
response. Context, action and model hashes are identity references; the adapter
does not authenticate the bytes behind those source references. The result is
not robust outside its declared model set and does not identify a
hand-conditional policy.

The checked-in matrix oracle campaign under `fixtures/` provides a complete
input/context/report trio that can be replayed with the command above. It is a
finite-set contract example, not a poker-tree or population measurement.

Private-card inference, lock enforcement in solver lanes and matched poker EV
campaigns remain open work for #460.

## Reach-adjusted paired root impact (#558)

`root_impact_campaign.schema.json` defines an offline, finite-model comparison
of a declared baseline and candidate policy in one exact decision context. The
adapter verifies SHA-256 digests for every referenced evidence file, requires
identical ordered legal actions across policies and scenarios, validates
scenario-dependent root reaches and opportunity mass, then passes normalized
rows to `pe_population_compare_root_policies_v1` through the
`pe-population-robust` CLI:

```bash
python3 research/population_calibration/root_impact_campaign.py campaign.json \
  --evaluator build/tools/pe-population-robust \
  --output build/population-root-impact.json
```

The paired deltas use the same finite opponent-model scenarios for baseline
and candidate. Root reach may change per scenario; opportunity mass remains
explicit. The report includes nominal, worst-case lower and weighted-q10 root
EV, paired deltas, coverage mass, source byte digests and standard-error
availability. The adapter verifies byte identity only: a digest does not
authenticate its source or verify that caller-supplied values came from that
source. The report therefore labels the inputs as caller-supplied and does not
claim a global strategy improvement, exploitability result or validity beyond
the declared finite model set.

This is the adapter and bounded contract layer. Source digests bind bytes but
do not authenticate the source. The earlier adapters do not infer
fold-conditioned pre-stack-off policies from observations; the bounded
`prestack_fold_reconstruction.py` adapter below reconstructs those ranges and
policy-dependent root reaches for a declared scenario. Broader multiway
side-pot variants remain outside these fixtures.

Each scenario can be labeled `in_domain`, `held_out`, or `misspecified`. The
report preserves per-scenario paired root EV and summarizes the worst paired
delta and negative findings separately for each split. The integration fixture
shows a positive in-domain result (+5.5) and a negative misspecified result
(-4.0), plus a held-out result of +3.5. Across the three equally weighted
scenarios, the average is +5/3 while the declared finite-set worst case is
-4.0. This is a bounded negative finding, not a population estimate. Reports
also name the unsupported claim that supplied EV, reach, and opportunity
values were semantically derived from their hashed files.

The campaign integration test also includes an independent four-hand payoff
oracle. It gives a frequency gap of 0.8 only 0.8 root-EV units at opportunity
mass 10, while a gap of 0.2 yields 20 units at mass 100. With the same 0.5
aggregate continuation frequency, continuing the two high-value hands yields
2 units while continuing the two low-value hands yields 0.1. These are exact
finite-table calculations that demonstrate ranking and hand-selection
ambiguity; they are not poker-tree measurements or evidence of population
profitability.

The PLO4 river regression now compares two continuing ranges with equal
aggregate weight 2.0 against the same fixed two-combo ranges for the other
players. Exact joint-deal enumeration gives blocker-conditioned masses 8.0 and
4.0 and player-0 root EVs of -10 and +20 chips. Its per-deal reference prices a
30-chip main pot eligible to all three players and a 20-chip side pot eligible
only to the two covering players. A separate exact tie fixture shares a
Broadway made from A-K and the T-J-Q board: the main pot ties three ways, the
side pot ties between its two eligible players, and all three net payoffs are
zero after 10/20/20-chip commitments. The fixtures condition on the declared
continuing ranges; they do not infer pre-stack-off fold policies or claim
population validity.

The domain now also exposes `pe_population_compare_root_policy_rows_v1` for
paired root evaluation when action values and baseline/candidate policies vary
by hand or decision row. It requires the same context, action order, row IDs
and normalized range weights across each finite model set; row-specific reach
is retained through the root aggregation. The fixture establishes the
hand-conditional aggregation contract. The native solver-report projection
described below feeds this API only after checking the solver report, analysis
rows, exact rule-row CSV, and resolved candidate policy artifact. The generic
campaign path remains caller-supplied and is not upgraded to solver evidence
merely by using the domain function.

The row API is now available through `pe-population-root-rows` and the
`root_policy_rows.py` research adapter. Its versioned campaign format is
`root_policy_rows.schema.json`; each finite model carries a complete set of
hand rows with baseline/candidate policies, action EVs, ranges, and policy
reach. The adapter checks source-byte digests and rejects mismatched row IDs,
action vectors, incomplete provenance, and resource overages before calling
the C domain evaluator:

```bash
cmake --build build --target pe-population-root-rows --parallel
python3 research/population_calibration/root_policy_rows.py campaign.json \
  --evaluator build/tools/pe-population-root-rows \
  --output build/population-root-policy-rows.json
```

This makes hand-conditional aggregation usable without collapsing policies to
one global action vector. Source digests bind bytes but do not authenticate
them; this campaign format still accepts caller-supplied row values. The native
adapter below can join count-consistent observation denominators through a
dataset-declared context hash and native per-hand rows. The context binding is
not authenticated by the observation source. Fold-conditioned pre-stack-off
reconstruction is provided separately by `prestack_fold_reconstruction.py`
below for a declared bounded scenario.

For native solver evidence, `pe-strategy-rules` can export resolved per-hand
candidate policies with `--policy-rows-jsonl FILE`. The native adapter then
joins that artifact with the v9/v10 solution report, native analysis JSONL,
validated rule report, and the exact rule-row CSV:

```bash
build/tools/pe-strategy-rules --context-csv context.csv --rows-csv rows.csv \
  --conditional-ev-provenance sha256:... --policy-rows-jsonl resolved.jsonl
python3 research/population_calibration/native_root_policy_campaign.py \
  --source-report solution-report.json --analysis-rows analysis-rows.jsonl \
  --rule-report rules.json --rule-rows rows.csv \
  --resolved-policy-rows resolved.jsonl \
  --evaluator build/tools/pe-population-root-rows \
  --output build/native-root-impact.json
```

The adapter fails closed unless context artifacts, exact traversal reach, row
identity, source policy, action order, and per-action EV provenance agree. It
reports a single frozen-solver scenario with unchanged upstream reach. Without
an observation dataset it has no population observation denominator. It keeps
population validity unsupported and remains a local solver-profile comparison,
not a population exploit or a global strategy-improvement claim. Multi-model
held-out evidence remain outside the single-profile native adapter; the
finite-model root-impact campaign supports `held_out` and `misspecified`
scenario labels. Fold-conditioned pre-stack-off reconstruction is covered by
the bounded adapter below.

An optional aggregate observation dataset can now be supplied to the native
adapter. Each observation must carry the native decision-context hash in
`solver_decision_context_sha256`, the same ordered action IDs and exact native
`solver_descriptor` values, and a count-consistent opportunity denominator.
The adapter verifies the observation
schema, counts, dataset digest, PLO4 variant, table size, native context hash,
and action ordering before it calls `pe_population_fit_observed_policy_rows_v1`
through `pe-population-observed-rows`:

```bash
python3 research/population_calibration/native_root_policy_campaign.py \
  --source-report solution-report.json --analysis-rows analysis-rows.jsonl \
  --rule-report rules.json --rule-rows rows.csv \
  --resolved-policy-rows resolved.jsonl \
  --observations observations.json \
  --evaluator build/tools/pe-population-root-rows \
  --frequency-evaluator build/tools/pe-population-observed-rows \
  --output build/native-root-impact.json
```

The report keeps the observed opportunity denominator, count coverage,
frequency intervals, source/candidate predicted frequencies, action gaps, and
held-out predictive scores alongside paired root EV. The native context hash
binding is declared by the dataset and is not authenticated by the observation
source; the report preserves that limitation. Aggregate frequencies still do
not identify a private-hand policy, selection bias remains uncorrected, and
population validity stays unsupported. Fold-conditioned pre-stack-off
reconstruction is covered by the bounded adapter below.

## Robust exploitation under model misspecification (#558)

`robust_exploitation.py` evaluates a bounded finite set of zero-sum payoff
matrices with an exact rational two-phase simplex oracle. Its campaign contract
is `robust_exploitation.schema.json` (`pe-population-robust-exploitation-campaign/v1`):
one declared reference model, compatible finite models with weights, coverage,
model splits, declared opponent profiles and SHA-256 source evidence, plus
optional stress models outside the declared set.

```bash
python3 research/population_calibration/robust_exploitation.py campaign.json \
  --output build/robust-exploitation-report.json
```

The report (`pe-population-robust-exploitation-report/v1`) compares four
policies on the same declared model set: the reference model equilibrium, the
nominal best response to weighted opponent profiles, the robust maximin policy
across all declared models and opponent actions, and a safety-constrained
exploit that maximizes nominal EV under a preregistered worst-case security
floor. It reports paired nominal/worst-case EV, per-model security regret,
bound violations, feasibility, observation coverage, scenario digests and
leave-one-model-out sensitivity. An infeasible floor is reported explicitly and
returns no policy.

Stress models for calibration uncertainty, chronological drift, hidden-card
identification, incorrect range composition, action-size mismatch and adverse
outside-set models are evaluated separately. Safety is claimed only against
the declared model set: an outside-set model can violate the floor, and the
report exposes that violation instead of claiming universal safety. Payoff
matrices and opponent profiles remain caller-supplied finite fixtures; they do
not establish population validity, a poker-tree measurement or a new solver
engine.

## Fold-conditioned pre-stack-off reconstruction (#558)

`prestack_fold_reconstruction.py` reconstructs continuing ranges and per-hand
root reach from declared pre-stack-off fold policies with real Hold'em cards.
Compatible joint deals across folders and continuers are enumerated exactly,
so cards held by folded players remove blockers from the continuing ranges.
The campaign rejects unequal baseline/candidate declared aggregate fold
frequencies, overlapping cards, invalid probabilities, inconsistent
commitments and zero-probability fold events:

```bash
python3 research/population_calibration/prestack_fold_reconstruction.py \
  research/population_calibration/fixtures/prestack-fold-reconstruction-v1.json \
  --root-policy-evaluator build/tools/pe-population-root-rows \
  --output build/prestack-fold-report.json
```

The checked-in fixture uses the fixed board `2c 3d 4h 5s 9c`, a folder range
`AsAh`/`ThTd` with weights 2/1, hero combos `AsKc`/`6hTh`/`6c7c`, and opponent
combos `KhKd`/`6s7s`. Baseline folds `AsAh` 25% and `ThTd` 100%; candidate
folds `AsAh` 75% and `ThTd` 0%. Both have the same declared aggregate fold
frequency 0.5, but different hand composition. Because `AsKc` blocks `AsAh`
and `6hTh` blocks `ThTd`, the exact hero root reach is 1, 1/4 and 1/2 under
baseline, and 0, 3/4 and 1/2 under candidate. The conditional hero range also
changes from weights 1/3, 1/6, 1/2 to 0, 1/2, 1/2. Fold and call action EVs
are -5 and +5/+5/+35/2 chips; `6c7c` ties `6s7s` with a 7-high straight and
splits the 30 main and 20 side pots, for +5 net after the 20-chip effective
commitment. Pot conservation and the 10-chip uncalled refund are checked.

The paired root comparison feeds the reconstructed policy-dependent reaches
and exact row action EVs to `pe-population-root-rows` through
`root_policy_rows.py`. With opportunity mass 300, the fixture baseline root
EV is -875, candidate root EV is 1250, paired delta is 2125, and root mass
changes from 175 to 125. The report requires the domain evaluator to agree
with the exact rational reconstruction and labels all inputs as declared
fixtures. The board is a fixed declared runout, not full preflop equity over
future boards. Canonical digests bind the declared bytes but do not
authenticate an external population source; tied pot shares use exact rational
splits and odd-chip rounding is not modeled. No population validity, global
strategy improvement or new CFR engine follows.

## PLO4 river blocker-sensitivity benchmark (#558)

`plo4_blocker_sensitivity.py` evaluates a bounded heads-up PLO4 river family
with a fixed board, pot, stack, rake convention, hero reach and declared
weighted opponent range. It builds compatible opponent models with equal
aggregate fold frequency (within a declared tolerance) but different
per-combo fold/call/raise policies. For every hero combo it computes the exact
hero-conditioned compatible fold/call/raise masses, check and bet EVs for each
bet size, per-combo fold dispersion and tails, decision flips with a tie
tolerance, and signed/weighted policy loss against a named
`full_information_feature_policy`. That policy uses all declared per-combo
model features and compatible showdown EVs, but never the actual hidden
opponent combo.

The explicit feature-limited arm is blocker-blind and aggregate-only: it uses
only declared aggregate response frequencies and the full opponent range
without hero-blocker filtering. Fixed-model evaluations are reported
separately from this bounded aggregate adaptation. The report includes the
nominal model, worst-case over declared compatible models, and an exact
pairwise showdown oracle covering overlapping private-card subsets, blockers
of folds and continues, zero compatible mass and ties. Equal policies give
zero policy loss and zero relative loss. The contract is
`plo4_blocker_sensitivity.schema.json` and the report contract is
`plo4_blocker_sensitivity_report.schema.json`.

```bash
python3 research/population_calibration/plo4_blocker_sensitivity.py \
  research/population_calibration/fixtures/plo4-blocker-sensitivity-v1.json \
  --output build/plo4-blocker-sensitivity-report.json
```

The checked-in fixture uses board `2c 7d 9h Ks 3d`, dead `4c`, pot 20, stack
100, a simple 1-chip initial-pot rake and bet sizes 10/20. All four declared
models have weighted aggregate fold frequency 1/2; the first three also share
call 1/3 and raise 1/6, while `compatible-no-raise` has call 1/2 and raise 0.
The nominal model has 2/3 hero-weighted decision flip rate and 0.95 weighted
policy loss; `compatible-call-heavy` is the worst case with 1.583333 weighted
loss and 0.252660 signed relative loss. `compatible-no-raise` matches the
full-information policy on all three hero combos, with zero loss and zero
relative loss, while the fixed nominal policy still has 1/3 flip rate and 1/3
loss on it. Hero combos `H1-AsQsJsTs`, `H2-AcKcQcJc` and `H3-8s8c8h8d` have
compatible reference masses 4, 5 and 5; blockers remove 2, 1 and 1 range weight
respectively (including 3-card and 2-card overlaps) and `H2` ties `O1`/`O2`
for a pair of kings. These are fixed synthetic fixture values, not population
estimates. The test cross-checks the conditional-mass operator against the
#455 action-mass fixture and uses an independent rational oracle.

Limits: the board, fixed hero-fold-to-raise branch, simple initial-pot rake
deduction and stack bet cap are declared fixture rules. The policy comparison
is local to this bounded river context. Digests bind declared bytes but do not
authenticate a population source or identify unique per-combo policies from
aggregate frequencies. No new CFR engine, live assistance, global EV claim or
population validity follows.
