# Native CFR and frozen PLO4 transfer policies

This comparison uses the [transfer fixture](../sequence_form/fixtures/plo4_transfer_v1.json)
and the [frozen neural campaign](results/plo4-transfer-v1.json). Native vanilla
CFR is solved independently on each of the seven river games. Neural networks
are trained only on the source game, then frozen for the six held-out games.
Each native checkpoint is a fresh solve. The [comparison archive](results/native-plo4-transfer-v1.json)
contains the native policies, independent certificates, timings, build identity
and summaries of the twelve neural runs.

The table gives exploitability divided by the initial pot of two units. Neural
columns are means across three seeds with the learned baseline. The archive
also includes the zero-baseline variants and sample deviations and ranges.
Lower is better.

| Split | Native 10 | Native 20 | DCFR+ | PDCFR+ |
| --- | ---: | ---: | ---: | ---: |
| Source | 0.0339 | 0.0169 | 0.1176 | 0.1209 |
| Board A | 0.0335 | 0.0167 | 0.1434 | 0.1454 |
| Board B | 0.0339 | 0.0169 | 0.1335 | 0.1355 |
| Ranges A | 0.0612 | 0.1198 | 0.2009 | 0.2009 |
| Ranges B | 0.0610 | 0.0355 | 0.1992 | 0.2044 |
| Both A | 0.0547 | 0.0737 | 0.2770 | 0.2800 |
| Both B | 0.0531 | 0.0266 | 0.2813 | 0.2847 |

Native exploitability need not decrease at every checkpoint. The neural values
are final frozen-policy evaluations at 20 training iterations. There is no
held-out neural time-to-target measurement in this campaign. Native process
times include its internal certification, while the separate verification times
cover the independent evaluators. The neural campaign records training and
inference timings and process peak RSS separately. These small synthetic games
do not establish a production speedup or cover the #284 native spot corpus.
The comparison supports a no-go for production integration on this evidence.
The [transfer time-to-target campaign](transfer_time_target.md) adds certified
neural checkpoints and censored target reporting for the same fixture.

## Reproduce and audit

Build `pe-plo4-lock-solve` as described in [the native pilot](native_neural_plo4.md)
and install the optional research dependencies. From the repository root, set
`BINARY` to the built executable and use a new output file.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
F=research/sequence_form/fixtures/plo4_transfer_v1.json
T=research/discounted_deep_cfr/results/plo4-transfer-v1.json
python research/discounted_deep_cfr/native_transfer_plo4.py \
  --fixture "$F" --transfer "$T" --binary "$BINARY" --output /tmp/native-transfer.json
python research/discounted_deep_cfr/native_transfer_plo4.py \
  --fixture "$F" --transfer "$T" --audit /tmp/native-transfer.json
python research/discounted_deep_cfr/native_transfer_plo4.py \
  --fixture "$F" --transfer "$T" --audit /tmp/native-transfer.json --binary "$BINARY"
python -m unittest research.discounted_deep_cfr.test_native_transfer_plo4
```

The audit re-evaluates every archived native and neural policy with both the
sequence-form LP and OpenSpiel, checks certificate metadata and policy hashes,
and recomputes the summary. Supplying `--binary` also compares the local
executable hash and build identity with the archive. Without it, native build
claims are checked for hash format only. Matching local files cannot establish
which executable originally produced the policies. The audit does not rerun
training or the native solver.
