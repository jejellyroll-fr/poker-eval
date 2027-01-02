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
of regret. A candidate selected with knowledge of that context can do better.

The report includes a separate independent minimax oracle, exact rational
feasibility and nominal tie-break certificates, candidate omissions using the
fixed full oracle, and leave-one-model-out scores. The source experiments
are retrospective and have different opponent families. The report provides
no prospective or population guarantee.

## Reproduce

```sh
python3 research/strategy_generalization/minimax_semantic_holdout.py \
  --output /tmp/minimax-semantic-report.json
python3 -m unittest discover -s tests/game_theory -p test_minimax_semantic_holdout.py
```

The output path must be new. The source report is rebuilt and checked before
the analysis runs.
