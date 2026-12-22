# Development-only blocker factorial v3 results

Protocol SHA-256: `62d7e80de0f504194c8899b7c29893a083b31fe2329f49e4c1b3136ebadd41bf`
Fixture SHA-256: `1d5117dc91e17b47feddae29a32c47c98cd739ce1fa552db1f973d30af589c44`
Evaluation result SHA-256: `2eaf54817940613f83488e43c542dfbcd3be57a408fda3c5b40333683089f09d`

Five development contexts and fifteen pure root-action evaluations were executed. Validation and final-test outcome artifacts were not read or evaluated. No candidate mixture or winner was selected.

## Matched development contrasts

All contrasts are descriptive. There are two independent development board families; no population inference is supported.

| Board family | Action | High-removal EV | Low-removal EV | High − low | Eligible mass high | Eligible mass low |
|---|---|---:|---:|---:|---:|---:|
| development-board-a | check | 100.716532951082 | 100.716532951082 | 0 | 3.000000000000 | 6.000000000000 |
| development-board-a | bet_50 | 100.067757636958 | 100.067757636958 | 1.42108547152e-14 | 3.000000000000 | 6.000000000000 |
| development-board-a | bet_100 | 100.135515273917 | 100.135515273917 | 1.42108547152e-14 | 3.000000000000 | 6.000000000000 |
| development-board-b | check | 100.716532951082 | 100.716532951083 | -2.84217094304e-14 | 4.000000000000 | 9.000000000000 |
| development-board-b | bet_50 | 100.067757636958 | 100.067757636958 | 0 | 4.000000000000 | 9.000000000000 |
| development-board-b | bet_100 | 100.135515273917 | 100.135515273917 | 1.42108547152e-14 | 4.000000000000 | 9.000000000000 |

## Frozen policy procedure on development contexts

These equal-context-weighted descriptive means apply the protocol's frozen action rules. The blocker-aware rule bets 50% pot when an eligible hero has at least one target-rank side card and checks otherwise. No mixture is fit and no winner is selected.

| Policy | Mean EV (chips) | Delta vs strength-only (chips) |
|---|---:|---:|
| strength_only | 100.067757636958 | 0.000000000000 |
| blocker_blind | 100.067757636958 | 0.000000000000 |
| blocker_aware | 100.392145294020 | 0.324387657062 |
| all_check_reference | 100.716532951082 | 0.648775314124 |

## Interpretation

The blocker intervention reduces compatible eligible joint mass in both development pairs. At the frozen native opponent profiles, response probabilities and root-action EVs are effectively identical between high- and low-removal arms (differences are at floating-point roundoff). Check has higher hero EV than either bet size on both positive pairs. The data therefore do not support an economic blocker effect in these two synthetic development families. The negative control is reported as a selector check, not as a blocker-positive case.

All certification results are bounded by 100-iteration native profiles and a 64-iteration candidate certificate budget. This is not a profitability or population-generalization result.

See `context-action-ev.csv`, `matched-blocker-contrasts.csv`, `candidate-policy-economics.csv`, `candidate-policy-summary.csv`, and `development-action-ev.svg` for deterministic outputs.
