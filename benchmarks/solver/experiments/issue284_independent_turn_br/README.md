# Issue #284 independent turn best-response check

The native export contains the average policy for a sampled 16-combo range
on Ks9d4c2h, seed 11, DCFR, 20 iterations. The native source used to build
the lane was commit 5236974b5128bb5b2bcf7c7160d06155b7d90d7a
(Release, CPU). The solver source is unchanged in the commit adding this check.

From the repository root, regenerate with the built pe-plo4-lane-a executable.

```sh
pe-plo4-lane-a --board Ks9d4c2h --combos 16 --iterations 20 --seed 11 \
  --turn-policy-export policy.json --output native-report.json
python3 research/strategy_generalization/verify_native_turn_br.py policy.json \
  --native-report native-report.json
```

The Python oracle enumerates compatible hand pairs and all 40 legal rivers
per pair using the independent Python Omaha ranker. It evaluates the frozen
policy and maximizes each player’s decisions by private hand and public
history, retaining opponent reach weights. The two native BR gaps agree within
5e-15 chips in this run. The report and policy must agree on game, range,
seed and iteration metadata. Their matching metadata alone does not establish
cryptographic provenance of the native report.

This is a fixed single-bet turn game with no river betting. It does not certify
full ranges, multi-size trees, river decisions or other boards. Timing and
memory fields in the native report depend on the machine.
