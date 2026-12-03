# Context scoped strategy rules

`pe_strategy_rules.h` exposes an opt-in post-solve rule extractor. The domain
API reads a frozen decision through a caller supplied batch callback, maps each
concrete hand to the existing typed hand features, and writes candidates to a
caller supplied buffer. It does not read files, serialize JSON, or run in the
CFR update path.

Every source must carry a complete `pe_strategy_context_v1_t` and the action
count from that same legal vocabulary. Applying a result requires an exact
context match. A BTN first-in rule therefore cannot be applied after a limp.
Only concrete hand masks are accepted in this initial API; abstract hand keys
need a separately validated mapping.

## Candidate metrics

Each candidate is a conjunction of at most `max_criteria` selected feature
dimensions and one deterministic `pe_hf_key`. The extractor enumerates all
observed conjunctions up to that bound. Candidates are retained even when a
configured threshold rejects them.

- `support_combos` counts rows, including zero reach rows.
- `support_weight` and `weighted_action_mass` use the supplied reach weights.
- `mean_action_probability` is weighted action mass divided by support weight.
- `dominant_combo_fraction` is the unweighted share of rows with a unique
  dominant action. Tied rows count toward support but not toward a dominant
  action.
- `dominant_probability_margin` is the gap between the largest and second
  largest weighted mean action probabilities.
- Conditional action EV is aggregated only when the source declares that EV
  kind and a row carries its full EV vector. Candidate EV weight/count and
  source provenance remain separate from probability/reach coverage; missing
  EV rows contribute no EV evidence. Raw counterfactual and best-response
  values are never relabeled as conditional action EV.

The weighted mean and per-combo dominant fraction remain separate. Mixed mode
returns the measured distribution. Dominant mode requires support,
probability, per-combo dominance, and margin thresholds. `source_action_mass`
is reported independently of rule thresholds, so hiding every fold rule does
not remove folds from the source strategy.

Candidate storage, maximum returned rule count, and batch size are explicit
resource limits. Candidate storage and batch size bound memory; `max_rules`
selects the highest support candidates using a deterministic tie break.
Exhausting the
candidate buffer returns `PE_STRATEGY_RULE_ERR_BUDGET`, sets
`budget_exhausted`, and leaves the result incomplete; callers must not present
that partial search as proof that no rule exists. Raw candidates are ordered
by qualification, support weight, support count, then predicate key.
Overlapping
rules are not summed: application picks the most specific qualifying rule
and reports the overlap count and distribution conflict flag.

This first increment supplies the C domain API and synthetic PLO4 preflop
fixtures. A file reader, JSON/CLI reference artifact, broader feature scaling
measurements, and validation beyond extraction remain follow-up work; extracted
candidates are not certified strategies.
