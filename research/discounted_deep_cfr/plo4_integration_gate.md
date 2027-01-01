# PLO4 neural integration decision

**NO-GO** for production integration on the current bounded synthetic evidence.
The 12 time-to-target runs did not reach 5% of the initial pot at any scheduled
checkpoint. The held-out pilot also shows higher mean joint board-and-range
exploitability than the source for every variant/baseline group.

The gate checks the frozen artifact and fixture hashes, all 132 exported policy
hashes, recorded agreement between the sequence-form and OpenSpiel
certificates, and checkpoint target accounting. It reports per-seed resource
measurements and paired joint-minus-source differences. It does not rerun
training or independently recompute certificates.

The two campaigns use different fixtures and cannot establish a native
cross-solver speed advantage. Native cross-solver comparison and full-game
prospective generalization remain unevaluated. A future result meeting the
target would still require review. The gate never approves production
automatically.

## Reproduce

From the repository root, using only the Python standard library

```sh
python3 research/discounted_deep_cfr/plo4_integration_gate.py \\
  --output /tmp/plo4-integration-gate.json
python3 -m unittest research.discounted_deep_cfr.test_plo4_integration_gate
```

See [time to target](plo4_time_to_target.md) and
[held-out transfer](plo4_transfer.md) for the numerical certification commands
and scope. The 5% threshold is the bounded diagnostic target from #284.
