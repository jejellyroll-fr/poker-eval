# Offline strategy explanation bundle v1

`strategy-explanation-v1.json` is a deterministic consumer-neutral evidence
bundle for the bounded PLO4 river intervention. It is generated from frozen
policy, target-row, combo-attribution and blocker-context artifacts. Each input
is listed by relative path and SHA-256 digest; the renderer verifies the bytes
before it emits a summary or detailed view.

The examples expose the board/tree, public decision history, hero combo, legal
actions, target-fit and transferred action distributions, per-combo conditional
action EVs and reach, controlled root-EV impact, and hero-conditioned opponent
action mass after the two bet histories. The artifact records both candidate
policy hashes and the composed-policy hashes used by the one-seat experiment.

The bundle includes a verified four-of-a-kind check/bet example, two
fold-to-call counterexamples with negative conditional call EV, blocker
conditioned opponent action masses, a profitable fixed-opponent deviation,
and the complete-profile NashConv tradeoff. It also shows opponent histories
whose conditional action masses are available but whose policy-dependent root
reach is zero. A uniform eight-model constructed stress set is labeled as a
finite proxy with population inference disabled.

Quantitative statements are scoped to one declared range/tree/policy set and a
frozen target-solver opponent. The node/combo losses are controlled policy
interventions with recomputed root reach. They do not identify separate causal
shares for blocker removal, showdown strength or opponent reaction. The bundle
also records unsupported population-level and causal claims without attaching
numeric values to them.

The "target solver" policy is a frozen profile, not an equilibrium: its
certified NashConv is 11.98 chips on a 52-chip pot. The certificates measure
exact best responses against it; comparisons with it hold for this particular
strategy only.

The schema is offline and has no provider or LLM dependency. A future consumer
such as fpdb-3, PreflopAdvisor or poker-claims-lab can read the stable evidence
IDs and structured claims, but this change does not modify those repositories
or define a user interface. Free-form narrative should remain unverified unless
reviewed; the deterministic renderer is the authoritative fallback.

Regenerate and test:

```sh
python3 research/strategy_generalization/strategy_explanations.py
python3 -m pytest -q tests/test_strategy_explanations.py
ruff check research/strategy_generalization/strategy_explanations.py tests/test_strategy_explanations.py
```
# Consumer manifest references

The consumer manifest retains the historical statuses of earlier pull requests.
The paths for #705, #706 and #713 identify their published artifacts. The
historical #712 downstream report has no published JSON at its recorded path.
Its separate registry binding is available at the manifest's
`supplemental_binding` path. The historical status remains
`SUPPLEMENTAL_BINDING_CREATED_DOWNSTREAM_REPORT_NOT_REGENERATED`.

