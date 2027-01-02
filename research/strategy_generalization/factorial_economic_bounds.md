# Development-only economic bounds

This audit asks how much the high-minus-low blocker contrast in bet-versus-check
advantage could vary under a shared opponent response rule. It uses only the
24 development pairs in the pinned physical generation 6 fixture. It does not
run a solver, read candidate outcomes, or evaluate validation or final-test
economic contrasts.

For each opponent hand, use the hero's showdown share of 1, 1/2 or 0. The
hero's checking payoff is the pot times that share. When the opponent folds,
the hero receives the pot. When the opponent calls, the hero receives the
checking payoff plus the bet for a hero win, minus the bet for a hero loss,
or the checking payoff for a tie. These are net root payoffs with no further
betting or rake.

The contrast subtracts the low-blocker bet advantage from the high-blocker
advantage after separately normalizing each compatible range. A shared
per-hand call probability lies in [0,1]. Its coefficient in the contrast is
the difference in compatible probabilities times the change from fold to call.
At a fixed pre-removal call rate, sorting coefficients per unit of raw
opponent mass and allocating the rate in ascending or descending order gives
the exact minimum or maximum. Fractional allocation at the boundary attains
the endpoint.

The [report](results/factorial-development-economic-bounds-v1.json) covers five
legal pot fractions and raw call rates of 0, 1/2 and 1. At rate 1/2 every
development pair admits both signs at each size. For half-pot bets the most
extreme endpoints across pairs are approximately -25.93 and +25.93 chips.
These are attainable bounds under the stated model. Each size and rate is
optimized separately, so endpoints need not correspond to one common policy
across sizes. The bounds do not establish realized EV, causal effects, or
prospective transfer.

```sh
python3 research/strategy_generalization/factorial_economic_bounds.py \
  --fixture research/strategy_generalization/fixtures/prospective-economic-factorial-v21-physical-generation-6.json \
  --output /tmp/factorial-development-economic-bounds.json
python3 -m unittest discover -s tests -p test_factorial_economic_bounds.py
```
