# Finite opponent model oracle (#460)

This tiny matrix fixture gives the finite-model evaluator a hand-checkable
reference independent of the implementation. Hero actions are rows, opponent
actions are columns, and the payoff matrix is:

```text
          opponent 0  opponent 1
hero 0        3           -1
hero 1        1            2
```

Against a fixed opponent mix of `[0.75, 0.25]`, the action values are
`[3 × 0.75 − 1 × 0.25, 1 × 0.75 + 2 × 0.25] = [2, 1.25]`.
Against `[0.25, 0.75]`, they are `[0.5, 1.75]`. The fixture assigns model
weights `0.8` and `0.2`, respectively:

- Weighted nominal action values: `[1.7, 1.35]`; action 0 is nominally best.
- With standard errors `[0.1, 0.2]` and `[0.2, 0.1]` and uncertainty
  multiplier `1`, the finite-set lower values are `[0.3, 1.05]`; action 1 is
  the maximin choice.

The test asserts these values and the resulting nominal/robust trade-off.
This is a deterministic contract test on a tractable matrix game. It is not a
poker-room measurement, a benchmark of the exact poker best-response solver,
or a robustness claim outside the two declared models.

The campaign is also checked in as a replayable artifact:
`fixtures/finite-model-matrix-oracle-context.json` declares the matrix,
`fixtures/finite-model-matrix-oracle-campaign.json` declares the two opponent
mixes and their conditional action values, and
`fixtures/finite-model-matrix-oracle-report.json` is the output of
`robust_campaign.py` and `pe-population-robust`. The run selected `action_1`
with nominal EV 1.35 and worst-case lower EV 1.05; `action_0` had nominal EV
1.70 and worst-case lower EV 0.30. The standard errors are synthetic fixture
inputs. Hashes identify the declared context and model payloads but do not
attest an external source.

`tests/test_population_robust_campaign.py` feeds the same matrix-derived
conditional EVs through the versioned campaign adapter and checks the emitted
report. This verifies the C domain primitive and the external manifest/report
boundary independently of any poker-game evaluator.

The calibration test also shows non-identifiability: combo-conditional action
policies `[1, 0]` and `[0, 1]` have the same aggregate action-0 frequency of
`0.5`. The aggregate calibration API therefore leaves
`hand_conditional_policy_identified` false.
