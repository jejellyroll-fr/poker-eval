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

Private-card inference, lock enforcement in solver lanes and matched poker EV
campaigns remain open work for #460.
