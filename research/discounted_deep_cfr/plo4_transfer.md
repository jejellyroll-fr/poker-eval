# Held-out PLO4 neural policy pilot

The [fixture](../sequence_form/fixtures/plo4_transfer_v1.json) declares one
training river board and weighted range pair, two held-out boards and two
disjoint held-out hand sets. Evaluation changes the board, the ranges, or both.
The paired joint splits use A with A and B with B. This is a small synthetic
pilot, not a full factorial study or a native solver benchmark.

Each seed trains on the source game only. The exported average networks are
then frozen and applied to every split without fine-tuning. The tensor includes
the acting player's cards, public board and betting history. It does not encode
range weights. The exact best-response certificate is conditional on each
split's declared finite game.

## Results

The [snapshot](results/plo4-transfer-v1.json) contains three seeds per variant
and baseline. Values are mean pot-normalized exploitability ± sample standard
deviation. Lower is better. The normalization is mean unilateral improvement
divided by the initial pot of 2 units.

| Split | DCFR+ learned | DCFR+ zero | PDCFR+ learned | PDCFR+ zero |
| --- | ---: | ---: | ---: | ---: |
| Source | 0.1176 ± 0.0260 | 0.1339 ± 0.0109 | 0.1209 ± 0.0263 | 0.1177 ± 0.0250 |
| Board A | 0.1434 ± 0.0156 | 0.1491 ± 0.0097 | 0.1454 ± 0.0149 | 0.1436 ± 0.0152 |
| Board B | 0.1335 ± 0.0241 | 0.1450 ± 0.0069 | 0.1355 ± 0.0243 | 0.1337 ± 0.0234 |
| Ranges A | 0.2009 ± 0.0106 | 0.1978 ± 0.0128 | 0.2009 ± 0.0108 | 0.2015 ± 0.0105 |
| Ranges B | 0.1992 ± 0.0310 | 0.2128 ± 0.0078 | 0.2044 ± 0.0348 | 0.1986 ± 0.0302 |
| Both A | 0.2770 ± 0.0234 | 0.2833 ± 0.0131 | 0.2800 ± 0.0259 | 0.2766 ± 0.0231 |
| Both B | 0.2813 ± 0.0231 | 0.2894 ± 0.0098 | 0.2847 ± 0.0260 | 0.2807 ± 0.0228 |

All 84 frozen policies agreed between the sequence-form LP and OpenSpiel
within 1e-6. Both-held-out results are substantially worse than source results
in this pilot. The games differ in their ranges and payoffs, so the difference
does not isolate a single cause. **No-go for production integration** on this
evidence. Broader training distributions and more held-out games are needed.

The campaign uses 20 iterations, 40 trajectories per player per iteration,
three training and value steps, 30 average-policy steps, alpha and gamma 2,
and CPU float32 networks. The snapshot records individual policies, hashes,
certificates, timings, peak process RSS and environment details.

## Reproduce

```bash
python research/discounted_deep_cfr/transfer_plo4.py \
  --fixture research/sequence_form/fixtures/plo4_transfer_v1.json \
  --output /tmp/plo4-transfer.json --iterations 20 --traversals 40 --seeds 1 2 3
python research/discounted_deep_cfr/transfer_plo4.py \
  --fixture research/sequence_form/fixtures/plo4_transfer_v1.json \
  --audit research/discounted_deep_cfr/results/plo4-transfer-v1.json
python -m unittest research.discounted_deep_cfr.test_transfer_plo4
```
