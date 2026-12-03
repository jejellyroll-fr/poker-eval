# Aggregate population observations (#460)

`observation.schema.json` defines the external-input-neutral
`pe-population-observations/v1` format. A record describes one complete
decision context and its legal action descriptors, opportunity denominator,
and observed counts. Dataset metadata carries the source reference, sampling
window, private-card visibility, showdown selection, censoring statement, and
the declared marginal-interval / symmetric-prior configuration.

Validate the checked-in synthetic example or another manifest with:

```bash
python3 research/population_calibration/validate_observations.py
python3 research/population_calibration/validate_observations.py path/to/observations.json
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

The solver-domain C API remains the owner of calibration math. This schema
validator only checks external input shape and counts; a source adapter must
map each validated action vector and opportunity count into
`pe_population_calibrate_frequencies_v1`. Selection-bias correction, private
card inference, held-out splits, lock enforcement, solver integration and
scenario EV campaigns remain open work for #460.
