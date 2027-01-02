# Minimax regret across two PLO4 contexts

The experiment uses the [safety semantic holdout](safety_semantic_holdout.md)
candidate policies and EV matrices. It fits the complete-policy mixture on
the training context, then scores the frozen weights on the second context.
Regret is relative to the best declared candidate for each opponent model.

The concealed score takes the maximum over models after averaging candidate
regrets. The observed score allows the model to be chosen after the policy
draw and averages the per-candidate worst regrets. The best observed
selection can therefore use a pure policy with minimum worst regret.

On the training matrix, the concealed mixture has approximately 0.918 chips
of worst regret, compared with 0.989 for the best pure policy. Allowing
observation of the draw raises the mixture's risk to approximately 1.837
chips. On the second context the frozen mixture has approximately 0.156 chips
of regret. The training-selected pure policy r1 has the same worst regret.
The hindsight-selected pure policy r3 has zero regret, so the mixture loses
approximately 0.156 chips against that hindsight baseline. These two held-out
models give a finite range of approximately 0.025 to 0.156 chips for the
mixture. The report also gives EV changes versus r0 for each model.

The report includes a separate independent minimax oracle, exact rational
feasibility and nominal tie-break certificates, candidate omissions using the
fixed full oracle, leave-one-model-out scores, and nominal tie-breaks under
each point-mass training prior. The witness certifies the selected mixture
itself. Its local regret fields use the remaining candidates, while
`regret_by_full_oracle` uses the declared fixed oracle. The source experiments
are retrospective and have different opponent families. The report provides
no prospective or population guarantee.

## Reproduce

```sh
python3 research/strategy_generalization/minimax_semantic_holdout.py \
  --output /tmp/minimax-semantic-report.json
python3 -m unittest discover -s tests/game_theory -p test_minimax_semantic_holdout.py
```

The output path must be new. The source identities and EV matrices are rebuilt
and checked before analysis. EV comparisons allow an absolute tolerance of
1e-8 chips and relative tolerance of 1e-12. The frozen report's derived
solutions and scores are checked against its own matrices. Analysis uses the
frozen values with exact rational arithmetic over their binary64 values.
The v1 report is retained as historical evidence. The v2 report adds the
selected-mixture witness, exact independent comparison, and sensitivity data.
