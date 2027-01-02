# Solver benchmark corpus

The versioned, solver-neutral benchmark format and comparison gate are defined
in [`benchmarks/protocol/v1/`](../protocol/v1/README.md). The runner and corpus
below remain the product-specific #231/#284 legacy track until each case has
the game manifest and independent verification evidence required by that
protocol.

This directory is the reproducible benchmark/validation layer for the sampled
solver. It deliberately **does not implement solver logic**: every case runs
the product-facing `pe-preflop-solve` binary with explicit inputs, captures its
native JSON report and enriches it with timing, memory, stop-cause and
per-street coverage metrics.

The separate #459 preflop transfer manifest is a structural input contract,
not a solver benchmark result. Validate its synthetic Hold'em/PLO4 zero-, one-
and two-limper cases with:

```bash
python3 benchmarks/solver/preflop_transfer_scenarios.py
```

Run the bounded, opt-in #459 conditional campaign after building the three
tools. It executes frozen first-in and target-pot solves for the declared
20/40/100 BB sweep, then passes each matched combo row to the transfer domain
contract through `pe-strategy-transfer-report`:

```bash
cmake --build build --target pe-preflop-tree pe-preflop-solve pe-strategy-transfer-report
python3 benchmarks/solver/preflop_transfer_campaign.py \
  --tree-builder build/tools/pe-preflop-tree \
  --solver build/tools/pe-preflop-solve \
  --transfer-report build/tools/pe-strategy-transfer-report \
  --output-dir build/preflop-transfer-campaign \
  --iterations 2000 \
  --ev-samples 64
```

The first-in tree keeps all legal root actions, including call; the manifest
maps that action to call explicitly and reports raise and total-continue mass
separately. For the target cases, prior limpers are represented as dead money
and do not act after the BTN decision. Results are per selected, disjoint combo
pair and carry empirical conditional action EV uncertainty. The runner reports
combo reach as unavailable and makes no population, multiway, or global
exploitability claim. It refuses to score rows when the solver action set,
combo coverage, EV coverage, or declared mapping disagree.

Run the separate active-limper experiment to keep each limper in the six-seat
betting game. It follows the declared fold/limp actions to the BTN node, then
compares that decision with the BTN first-in node from the same frozen solve:

```bash
python3 benchmarks/solver/preflop_transfer_active_multiway.py \
  --tree-builder build/tools/pe-preflop-tree \
  --solver build/tools/pe-preflop-solve \
  --transfer-report build/tools/pe-strategy-transfer-report \
  --output-dir build/preflop-transfer-active-multiway \
  --iterations 2000 \
  --ev-samples 64 \
  --raise-cap 1 \
  --max-range-assignments 1000000
```

The campaign uses six explicit per-seat ranges, a declared one-raise cap, and
the 20/40/100 BB sweep. For each variant it matches the BTN actor and stack
across RFI, every single-limper seat (seats 2, 3 and 4), and every two-limper
seat pair. The position profiles use the same synthetic per-action weights
within each limper count, so seat movement is not confounded with a changed
declared response frequency. These weights are experimental controls, not
population estimates. The output validates that blinds, limpers and BTN are
active at each target node and records active seats, tree node, ranges,
policy/action evidence and scope. It enumerates blocker-compatible six-seat
range assignments and multiplies the frozen solver probabilities for each
preceding fold or limp. Exact `combo_reach_weight` values are normalized to the
legal root joint range mass; range summaries also report the probability of
reaching the BTN history and combo weights conditioned on that history. If the
declared Cartesian range product exceeds `--max-range-assignments`, the report
marks that scenario `unsupported_budget` and emits no partial mass.
Complete ranges marked as unmaterialized by the tree builder likewise receive
an explicit `unsupported_unmaterialized_complete_range` status.

These are local BTN decision and root-reach-weighted regret measurements under
the declared ranges and frozen sampled-solver policy. They are not population
estimates or full-game best-response certificates. Conditional action EVs
remain sampled estimates with the reported per-combo uncertainty bounds. If
the solver did not retain every required average-policy or BTN action-EV row,
the report records the missing-combo count and marks the range aggregate
unsupported rather than averaging only the visible subset.
Rejected action mappings and missing conditional EV rows are retained as
per-combo assessment errors and also prevent a range average.
The output uses the versioned `pe-preflop-transfer-active-multiway/v2` schema;
its `conditional_history_reach` now comes from exact range-and-policy
enumeration, while the manifest estimate is preserved separately as a
reference field.

For small synthetic target trees, `preflop_transfer_continuation.py` provides
an independent exact continuation evaluator. It takes weighted hidden deals,
terminal focal-player utilities, information-set policies for the native target
and frozen opponents, and explicit source-to-target action mappings at each
focal information set. It evaluates both policies in the same target tree.
Missing mappings on reachable focal continuations are rejected. The evaluator
checks information-set consistency and perfect recall and enforces a node
budget. Its rational results cover only the supplied finite tree. The active
multiway campaign does not export the full continuation policies needed to run
this oracle, so its local EV results remain local.

Run the oracle fixtures with
`python3 benchmarks/solver/test_preflop_transfer_continuation.py`.
The hidden-deal fixture demonstrates that matching root actions can still
produce different values after a later decision. This is a fixed-opponent
comparison, without a best-response or population certificate.

## Splash sensitivity (#586)

`pe-preflop-solve --root-dead-money` roots the classic blind layout plus an
externally funded splash. `splash_sensitivity.py` solves one fixed four-seat
game per splash amount (0, 0.5, 1, 2, 5 and 10 BB by default) with the same
blinds, stacks, ranges, seed and budgets, then measures how far each policy
moved from the zero-splash baseline. The game is the committed preflop JSON
tree `benchmarks/solver/splash_open_tree.json`. Seats 0 and 1 post the blinds;
seats 2 and 3 post nothing and act first. Seat 2 folds or opens, seat 3 and the
small blind fold to the open, and the big blind folds or calls. So a splash
moves a voluntary open from a seat with nothing invested, as in the issue.
Pass `--no-tree` to solve the generated fold/all-in lane instead.

```bash
python3 benchmarks/solver/splash_sensitivity.py \
  --solver build/tools/pe-preflop-solve \
  --output-dir build/splash-sensitivity \
  --artifact benchmarks/baseline/pe_splash_sensitivity.json
```

Every run is checked before its numbers are used: the root pot must be
`0.5 + 1 + splash`, no seat may be debited, the amount to call stays 1 BB, the
minimum raise stays 1 BB, the root seat still loses exactly its own post by
folding, and every root decision must see that pot. The root seat posted
nothing, so its fold loses 0 BB whatever the splash. Each splash is solved
twice and the two frozen policies must agree bit for bit. A failed check or a
non-reproducible run stops the sweep and no artifact is written.

With the tree, the sweep also checks the open from its own arithmetic. A tree
raise size is the chip increment over the current 1 BB bet, and the opener pays
the new bet minus its own post. The fixture raises by 5 BB, so seat 2 opens to
6 BB and pays 6 BB from a stack that posted nothing. The node after the open
and the big blind node reached by folding must both show the root pot plus
those 6 BB, and both seats must match the 6 BB bet. With the 10 BB splash both
pots are 17.5 BB. The `voluntary_open_after_splash` check repeats the
comparison on the published rows; a missing node or a different pot or bet
fails the sweep.

Each report carries a `game_fingerprint` that covers the solved root as well
as the options: the game and players, the street and board, the blinds, ante,
minimum raise, stacks, root posts, the externally funded dead money and the
ranges. The `--ev-output` JSONL manifest carries the same value as its
`context_identity`, with `context_identity_kind="game_fingerprint"`, so an EV
export and its report name the same game. The sweep refuses a report without
one, refuses an EV export whose identity differs from its report, and refuses
two splash amounts that publish the same fingerprint, because that is one
result reused, not two measurements. The same value keys the solver checkpoint: `--resume` refuses a
checkpoint whose game fingerprint differs, so a run that was checkpointed with
zero splash cannot continue a splash solve. For the same reason, `--resume`
refuses a checkpoint written before the fingerprint covered the root (the old
fingerprint could not tell two splash games apart); restart the solve without
`--resume`, as described in
[`docs/cfr/guides/preflop_solver_checkpoints.md`](../../docs/cfr/guides/preflop_solver_checkpoints.md). The checked-in fixture
`tests/check_pe_preflop_checkpoint_identity.cmake` proves both directions
(0 to 10 BB, 10 to 0, 0 to 0.5 BB, and changed stack or range) and that the
same game resumes.

Each run also records its decision structure: every decision node, the seat
that acts at that node, the board and the sorted legal action labels, plus a
SHA-256 fingerprint of that list. The pot and the probabilities are excluded,
because the splash changes the pot by design. The structure of every splash
run must equal the zero-splash structure; a missing node, a moved actor or a
different legal action set fails the `decision_structure_stable` check, so a
measured policy movement cannot come from a changed tree. Each case keeps its
own structure under `decision_structure`, and the top-level `decision_structure`
block carries one fingerprint per splash. This checks the exported decision
rows, not the solver's internal tree: a change no exported decision row sees
would not be detected.

The policy movement is the mean total-variation distance between the zero and
nonzero splash action probabilities over the infosets both runs share, with
that coverage reported. Two runs are compared per seat and hand class, because
the export names each class with one sampled combo and a splash can change
which combo that is; the class is the same infoset. EV deltas are differences
of sampled conditional action EVs. The class key also carries the node. The
seats between the opener and the big blind can only fold to the open, because
the case is the big blind facing it, so a call or reraise there is not
measured. The artifact also carries `open_sensitivity`: the root raise
probability per splash, with its shift from the zero-splash run. It is given
two ways: `range_probability`, weighted by each exported class's combo count
(6 for a pair, 4 suited, 12 offsuit), which says what the range opens; and
`mean_probability`, the plain mean over the exported classes. That number
answers what the splash does to the open. Because the weighting normalises
over the exported classes, the sweep also checks that those classes are
exactly the opener's declared range: a class missing from the export, or a
class the range does not name, fails `open_range_matches_declared` instead of
quietly changing the number. The checked-in
`benchmarks/baseline/pe_splash_sensitivity.json` is one run of this command;
its best-response values are sampled estimates without a confidence interval,
so they show movement, not a Nash certificate.

### Six seats, PLO4 and the cost of reusing a policy

`--players 6` solves the committed `splash_open_tree_6max.json` instead: seat 2
opens, seats 3, 4 and 5 and the small blind fold, and the big blind folds or
calls. Everything else is unchanged: the same blind root, the same 6 BB open
and the same checks. `--game plo4` solves the same tree with four-card hands. A
PLO4 range names concrete combos (`--range0 AsAhKdQd,KsKhQcJc`), because a
four-card combo is its own infoset. The open frequency is then the mean over
the exported combos, and the artifact says so instead of claiming a hand-class
weighting.

Every baseline this sweep writes carries `strategy_transfer`: the default
four-seat run, the six-seat run and the PLO4 run all publish it, so the three
files share the same top-level fields. For every infoset the zero- and splash
runs share, the splash game's conditional action EVs are weighted by the
zero-splash policy and compared with the splash policy's own weighted EV. The
block states its direction and scope once, then gives one entry per splash
with the mean and maximum of that difference; the per-case rows do not repeat
that legend. A shared infoset is scored only when its action-EV row names
every action the policy names. A row with a missing action EV, or a scored
count that does not equal the comparison's shared infosets, fails
`transferred_strategy_cost_reported`, so the mean is never taken over a
partial set. This is the local cost of reusing a strategy, not a full-game EV:
it carries no reach weight, so it does not say what a player loses by playing
the old policy from the start of the hand.

```bash
python3 benchmarks/solver/splash_sensitivity.py \
  --solver build/tools/pe-preflop-solve --players 6 \
  --output-dir build/splash-6max \
  --artifact benchmarks/baseline/pe_splash_sensitivity_6max.json

python3 benchmarks/solver/splash_sensitivity.py \
  --solver build/tools/pe-preflop-solve --game plo4 \
  --range0 AsAhKdQd,KsKhQcJc --range1 2s2h3d3c,4s4h5d5c \
  --range2 6s6h7d7c,8s8h9d9c --range3 TsThJdJc,QsQh9s9h \
  --output-dir build/splash-plo4 \
  --artifact benchmarks/baseline/pe_splash_sensitivity_plo4.json
```

The committed six-seat run moves the weight-averaged open from 62.85 % to
99.93 % at a 10 BB splash, close to the four-seat 58.29 % to 99.96 %. The
committed PLO4 run uses two declared combos per seat and moves the open from
99.99 % to 100 %, because those combos open in both games; the responding
seats move much more (max total variation 1.0000), and the mean local cost of
reusing the zero-splash policy is 1.91 BB at a 10 BB splash. That 1.91 BB
belongs to this two-combo range. A wider run with three combos per seat (the
most four seats can hold without two seats sharing a card) measures 1.30 BB
mean and 8.75 BB maximum at the same splash, because those combos open far
less at zero splash and the splash moves them further. The default
four-seat run measures 0.41 BB mean and 8.62 BB maximum over its 84 shared
infosets at the same splash. Its 2 BB mean is slightly negative (-0.15 BB): at
this budget the frozen-policy conditional EVs do not resolve a cost below
5 BB, and a negative mean is sampling noise, not a gain from the splash. Those
numbers are for the declared ranges and budget only. They do not say that a
player should open any wider with a splash.

The benchmark trees are reused from `examples/`; there are no benchmark-only
copies that can drift from the examples used by Studio and the CLI.

## Quick start

Build the solver:

```bash
cmake -S . -B build \
  -DCMAKE_BUILD_TYPE=Release \
  -DBUILD_TESTS=OFF \
  -DBUILD_EXAMPLES=OFF \
  -DBUILD_BINDINGS=OFF \
  -DBUILD_GPU=OFF \
  -DENABLE_OPENMP=OFF
cmake --build build --target pe-preflop-solve --parallel
```

Run the small cross-variant structural smoke suite:

```bash
python3 benchmarks/solver/run_benchmarks.py \
  --suite smoke \
  --iterations 64 \
  --repeat 2 \
  --check-reproducibility \
  --strict
```

Run the longer Hold'em learning probe used by CI:

```bash
python3 benchmarks/solver/run_benchmarks.py \
  --case holdem_flop \
  --iterations 10000 \
  --repeat 2 \
  --check-reproducibility \
  --strict
```

CI additionally requires every learning-probe run to contain at least one
`non_uniform_rows` entry, so a deterministic regression that leaves every
strategy at the initial uniform policy cannot pass merely by reproducing the
same broken result twice.

Run the whole cross-variant corpus with its checked-in iteration budget:

```bash
python3 benchmarks/solver/run_benchmarks.py --suite standard --strict
```

Run a longer qualification pass without editing the manifest:

```bash
python3 benchmarks/solver/run_benchmarks.py \
  --suite standard \
  --iterations 50000 \
  --output-dir build/solver-benchmarks-50k
```

List cases:

```bash
python3 benchmarks/solver/run_benchmarks.py --suite standard --list
```

A specific case can be selected with `--case`, for example:

```bash
python3 benchmarks/solver/run_benchmarks.py \
  --case plo6_river \
  --iterations 10000
```

## Corpus

`cases.json` covers:

| Variant | preflop | flop | turn | river | preflop -> river |
|---|---:|---:|---:|---:|---:|
| NLHE | yes | yes | yes | yes | yes |
| PLO4 | yes | yes | yes | yes | yes |
| PLO5 | yes | yes | yes | yes | yes |
| PLO6 | yes | yes | yes | yes | yes |

The street trees under `examples/plo_hu_streets/` encode betting geometry,
street, board snapshots and stacks; the number of private cards is selected by
`--game`, not by the tree. PLO4 therefore intentionally reuses the PLO5 tree
shape. The Hold'em turn/river coverage cases reuse the same legal pot-sized
betting geometry. Hold'em's full-tree case uses its native NLHE example.

Full multi-street cases use the `large` board abstraction so a qualification
run has a bounded state space. Single-street cases keep exact boards.

## Paired flop-lead controls (#447)

The runner accepts an optional `paired_tree_controls` array alongside the
existing `pe-solver-benchmark-cases/v1` cases. Each pair names its baseline and
intervention cases, the exact flop node, the added bet size, its new branch
root, and the ordered preflop limp / BTN isolation / CO call path. The
validator requires identical game settings and identical common tree nodes;
the intervention may add only the declared action and its reachable subtree.
It verifies the CO/BTN actor and street sequence, resolves each native
`raise` action through that node's bet profile, and records SHA-256 hashes of
both source trees. Each case also declares the flop pot and remaining stacks;
the validator checks the lead-node snapshots against those frozen values, so
two consistently wrong trees cannot pass as a valid pair.

The checked-in synthetic contract contains paired controls at 20, 30 and 40 BB.
Each pair preserves its stack-specific flop snapshots and differs only by the
declared lead branch. It can be checked with:

```sh
python3 benchmarks/solver/paired_tree_validation.py \
  --manifest tests/fixtures/issue447_paired_cases.json \
  --repo-root .
```

`run_benchmarks.py` validates any pairs in the selected case manifest before
launching solver runs. These are structural fixtures only; they are not
measured PLO4 results or strategy-quality certificates.

An opt-in bounded campaign now reuses these pairs, the existing solver
benchmark runner and the native conditional-EV sampler:

```sh
python3 benchmarks/solver/issue447_campaign.py \
  --solver build/tools/pe-preflop-solve \
  --output-dir build/issue447-campaign \
  --range0 AsAhKdQd --range1 KsKhJcTc \
  --combo-pair double_pair=9s8s7d6d:AcAdQcQh
```

It expands the three stack pairs across three distinct fixed seeds for each
explicitly selected combo pair (36 runs for the two strata above). CO and BTN
combos are checked for four-card validity and card conflicts before the run.
Each pair is reported as its own stratum; the runner does not average them into
a population estimate. The report records the solver/backend, iteration, BR
and action-EV sampling settings. The decision report includes per-row action
probabilities and conditional EV estimates with standard errors. Its
blocker-conditioned range aggregates report limp, BTN isolation, CO fold, CO
call and flop-lead frequencies with their path denominators and root joint
  masses. It also reports reach-weighted local EV loss at the CO response and
  flop decisions, with best-action EV, policy-weighted EV and exact reach mass.
  Decision rows retain action-level standard errors; aggregated local losses
  are point estimates and are not confidence intervals. The baseline tree
  reports zero lead mass when the call path is reached; missing positive-reach
  rows and unknown flop action labels remain explicitly unsupported. The paired
  fixture adds a half-pot lead.
The action EVs force an action, then
roll out the solver's frozen average policy to terminal utility; they retain
prior contributions (root fold is −0.5 BB here), so they are not node-
incremental and fold is not normalized to zero. The joint probability is a
fixture-level path probability, not a population-weighted estimate. Results
are marked empirical and exploratory: this tree is a simplified continuation
ending at the declared flop branches, and the run does not provide an
independent oracle comparison, a common-game strategy lift or a deterministic
Nash certificate. It cannot establish a general flop-lead hypothesis or vendor
ranking.
The explicit range arguments support separate discovery runs; because range
selection can follow observed reach, those runs must be labeled exploratory
unless their range/holdout selection was frozen in advance. The default legacy
`--range0`/`--range1` pair remains available for a single-pair smoke campaign.
The campaign report uses schema v4 and also summarizes conditional
fold-frequency deltas by combo pair and stack. It counts undefined paths
separately and reports only a descriptive sample SD across fixed seeds, not a
confidence interval. Local EV loss is best action EV minus policy-weighted EV
within the same decision; prior contributions cancel in that difference. The
report remains exploratory and does not provide the independent common-game
evaluation or strategy lift required for a full #447 conclusion.

## Weighted batch campaign orchestrator (#536)

`batch_orchestrator.py` runs many independent protocol v1 jobs and aggregates
their independently verified reports. It does not add a second solver or a new
benchmark report format. A campaign manifest
(`pe-solver-batch-campaign/v1`, schema in `batch-campaign.schema.json`) lists
existing `pe-benchmark-command/v1` specs with an explicit positive `weight` and
an optional `required` flag. Each spec is validated with its
`pe-benchmark-game/v1` manifest before any job starts.

The job ID is the SHA-256 of the canonical game-manifest hash plus the full
command-spec configuration, excluding only the mutable `run_id`. Two jobs with
the same configuration therefore collide and are rejected even if their
`run_id` values differ. Every execution goes through
`benchmarks/protocol/v1/run.py` in its own `attempts/<job_id>/attempt-NNN`
directory. A successful result is written once to `results/<job_id>.json`; a
later run reuses it without adding an attempt or overwriting evidence. Failed
attempts are retried up to `max_attempts` with new attempt directories.

Local workers are bounded by `workers` and by `max_total_threads`, which
accounts for each job's declared thread count. Results are aggregated by the
explicit job weights in deterministic manifest order. The report records
per-job quality, verification status, strategy hash, target status, coverage,
failed jobs and the aggregate weighted mean and worst quality. A quality
certificate is emitted only when every job is completed and verified, all
quality definitions match and every target is reached; a failed, missing or
incompatible job is listed explicitly and prevents the certificate. The
aggregate is marked `partial` when coverage is below one instead of treating
missing boards as zero.

```bash
python3 benchmarks/solver/batch_orchestrator.py validate campaign.json
python3 benchmarks/solver/batch_orchestrator.py run campaign.json \
  --output-dir build/batch-campaign --output build/batch-report.json
```

This first bounded implementation supports explicit boards and weights only.
Suit-isomorphism enumeration is rejected until all rules, dead cards and
weighted ranges prove symmetry, and a transport-neutral multi-machine worker
protocol is not yet implemented. The manifest hash, command-spec hashes,
seeds, environment metadata and immutable result hashes remain in the report
for later history and orchestration layers.

## Reproducibility contract

The default baseline is intentionally conservative:

- `external-mccfr`;
- `cpu_ref`;
- one CPU thread;
- `f64`;
- deterministic seed `20260906`;
- `--target-mbb 0`, so a benchmark always runs to its iteration budget;
- explicit memory and description-table budgets;
- one showdown sample and a fixed BR sample count.

`--check-reproducibility` compares only deterministic solver fields. Timing
and measured memory are recorded but are **not** required to be byte-for-byte
identical across runs.

The reproducibility fingerprint hashes the sorted strategy rows:

```text
street + hand + tree node + actor + action frequencies + board
```

EV display rollouts are intentionally excluded from that fingerprint.

## Output

Each run gets its own directory:

```text
build/solver-benchmarks/
  selection.json
  summary.json
  summary.csv
  holdem_flop/
    run-1/
      benchmark.json
      solver-report.json
      stdout.log
      stderr.log
```

`solver-report.json` is the native `pe-preflop-solve/v1` report.
Its `game_fingerprint` names the solved game (root posts, dead money/splash,
stacks, blinds, ranges and tree content) and equals the checkpoint game hash,
so a report and a checkpoint cannot name different games. Its `stack`,
`small_blind`, `big_blind` and `ante` fields echo the command line. The `root` object describes the root that was actually solved, which a
tree can override: `source` (`blinds`, `explicit-posts` for a `--root-posts`
root or a native Monker preflop tree seated from its header, or `postflop`),
`street`,
`first_to_act`, `pot` (posts plus dead money, or the postflop pot),
`dead_money`, `min_raise` (the smallest raise increment at the root, e.g.
the straddle over a straddled header), and per-seat `posts` and `stacks`
(before the posts; a seat whose post is its whole stack starts all in).
`benchmark.json` uses `pe-solver-benchmark/v1` and adds the measurements below.

### Performance

The runner records three separate wall-clock measurements:

- `solve_elapsed_seconds`: from the existing unbuffered `solver created`
  telemetry marker until the solver-owned `solve_loop_end` telemetry event;
- `elapsed_seconds`: the complete CLI subprocess lifetime, including watcher
  shutdown, strategy report generation, per-action EV display rollouts, JSON
  output and cleanup;
- `post_solve_elapsed_seconds`: the difference between those two values, useful
  for spotting CLI/watch/report/materialisation cost.

Using `solve_loop_end` deliberately excludes the CLI's stop-watcher shutdown
latency. On very short solves that latency can be tens of milliseconds and
would otherwise dominate the measured solve time.

`iterations_per_second` is derived **only from `solve_elapsed_seconds`**. An
exhaustive `--report-rows 0` run can spend much longer walking and rendering
strategy rows than solving; that report work must not depress solver
throughput or make variants with more visible infosets look artificially slow.

The performance output also records:

- actual/requested iterations;
- solver infosets;
- infosets per 1,000 iterations.

### Memory

The runner consumes the solver's existing telemetry and records:

- peak measured footprint;
- final footprint;
- storage bytes;
- adapter bytes;
- description-table bytes;
- bytes per infoset;
- storage bytes per infoset;
- whether descriptions were capped.

"Peak measured" means the largest heartbeat/final footprint observed by the
solver. It is not an OS RSS high-water mark.

### Convergence

- guarantee classification;
- empirical BR/exploitability values;
- BR sample count;
- stop cause.

### Per-street coverage

For each of preflop/flop/turn/river the runner records:

- decision nodes present in the tree;
- strategy rows materialized in the report;
- uniform vs non-uniform rows;
- tree nodes that have at least one reported strategy row;
- unique boards represented;
- decision-node coverage;
- share of materialized infosets;
- share of non-uniform rows.

With `report_rows=0` the report is *requested* exhaustively. The result is only
published as `exhaustive=true` when all of the following hold:

- the description table was not capped;
- the reporter emitted its completion marker;
- the normalized hand-table row count exactly equals the solver's retained
  strategy/infoset count from `report_phase=starting`.

`--strict` rejects an uncapped exhaustive request when those cardinalities do
not match. This prevents a deterministic reporter/parser regression from
silently publishing incomplete street coverage as exhaustive.

A non-uniform row is a practical signal that the infoset moved away from regret
matching's initial uniform policy; it is not mislabelled as an exact
traversal-visit count.

### Sampling policies (ISS-232)

The solver now exposes a sampling-policy axis (`--sampling-policy`,
`--street-replicates`) and emits `street_stats street=... visits=... updates=...
chance_samples=... unique_infosets=... uniform_rows=...` telemetry at the end of
every external-sampling solve; the runner parses it into
`benchmark.street_stats`. `cases_street_balance.json` holds standard vs
street-balanced twins of the full-tree case (same tree, seed, ranges,
abstraction and memory budget) so the per-street effect of a policy can be
measured under an equal iteration budget:

```
python3 run_benchmarks.py --manifest cases_street_balance.json --output-dir <dir>
```

`PE_SAMPLING_STREET_BALANCED` replicates a chance draw into street *s*
`street_replicates[s]` times per visit and returns the mean of the replicates,
which is the unbiasedness correction: each replicate is an independent unbiased
trajectory, so deep streets receive that factor more useful updates per
iteration while the game being solved is unchanged.

### Storage-tier accounting (ISS-235)

The solver exposes a resolved storage-tier axis (`--memory-policy`: `full`,
`compact`, `recompute-deep`). `cases_storage_tiers.json` holds storage twins of
the full-tree case per variant (same tree, seed, ranges, abstraction, iteration
and memory budget) with precision forced to `f32`, so the staged compact
precision actually stages and the resolved tier actually trades:

```
python3 run_benchmarks.py --manifest cases_storage_tiers.json --output-dir <dir>
python3 storage_tier_report.py --summary <dir>/summary.json --selection <dir>/selection.json --output benchmarks/baseline/pe_storage_tiers.json
```

Every figure in the comparison is copied from the runner's measurements — the
exact `solver_accounting` bytes (resolved tier, retained/recomputable bytes,
recompute calls, bytes saved vs full), solve-owned wall clock and the
exhaustive-report strategy fingerprints (published as
`strategy_matches_baseline`; no verdict is attached). Only family grouping and
ratios are computed. The checked-in artifact at
`benchmarks/baseline/pe_storage_tiers.json` is a machine-specific baseline.

### Storage tiers at scale (ISS-247)

`cases_storage_tier_scale.json` carries two family kinds over the same
storage twins:

- `*_scale_*` — a large iteration budget (20k) under a hard memory budget
  (128 MiB) that does *not* bind. The comparison is throughput, peak and
  storage ratios at equal iteration counts, so the exhaustive strategy
  fingerprints must match the `full` baseline.
- `*_budget_*` — a deliberately tight RAM budget (`--max-ram 4`,
  `--desc-limit 1`) so every tier is stopped by `memory_budget` at a
  different iteration. Each budget case declares
  `expected_stop_cause: "memory_budget"` so the runner accepts the clean
  early stop instead of flagging it; the comparison is iterations and
  infosets *reached*.

```
python3 run_benchmarks.py --manifest cases_storage_tier_scale.json --suite tiers  --output-dir build/solver-benchmarks-scale
python3 run_benchmarks.py --manifest cases_storage_tier_scale.json --suite budget --output-dir build/solver-benchmarks-budget
python3 tier_scale_report.py \
  --summary build/solver-benchmarks-scale/summary.json \
  --summary build/solver-benchmarks-budget/summary.json \
  --selection build/solver-benchmarks-scale/selection.json \
  --output benchmarks/baseline/pe_storage_tier_scale.json
```

`tier_scale_report.py` accepts a repeated `--summary` precisely so the two
suites can be run (and re-run) independently and still land in one
artifact.

A budget case's `memory_accounting` is real, and so is its
`metrics_available`. Issue #249: a `memory_budget` stop lands before the first
best-response measurement, so the solver reports `metrics_available=0` and the
validator accepts the `unspecified` guarantee that goes with it — but only
when the case declared the early stop. The storage accounting itself never
needed a measurement and is filled either way, which is what makes
`memory_policy` on the `memory` line name the tier that actually ran rather
than `full` for every tier. The `progress is not complete` relaxation stays:
an early stop genuinely is incomplete, and that is a separate question from
whether the metrics were lost. That statement is checked twice: the validator
reads it from stdout, and `validate_native_report()` requires the native
report's boolean to say the same thing — one run cannot archive two
contradictory answers about whether its convergence block was measured.

The estimator behind the exploitability is cross-checked the same way (issue
#274): `metrics.br_estimator` in the report must agree with the
`br_estimator=` field on stdout. `metrics.br_mode` alone cannot carry that
statement, because both estimators report `sampled`; the name is what keeps a
one-rollout maximum from being archived under the confidence-guided label.

Per-street query latency — the phase-6 item that total solve time cannot
show — is measured by `query_latency_probe.py`, which drives the solver's
own `--interactive` protocol (one process per tier *and street*, then one
`query <cards>` round trip):

```
python3 query_latency_probe.py --output benchmarks/baseline/pe_query_latency.json
```

Two protocol details are load-bearing, and getting either wrong silently
erases what the probe exists to measure (after issue #250 the answer is that
the tiers agree within noise — the earlier spread was the commit sweep):

- **A query is only cold once per process.** Every query re-materialises
  and *retains* the spans it touches, so a second query against the same
  solve is already warm. One process per (tier, street) is started, and the
  first query in it is reported as `cold_seconds`; the rest are warm.
- **The startup report warms the storage.** With `--report-rows 0` the
  solver prints an exhaustive strategy report *before* the interactive
  handshake, and that report calls `pe_solver_strategy` for every infoset —
  re-materialising exactly the spans a drop pass evicted. On the reference
  machine that alone collapses the three tiers to within 3 % of each other.
  `--startup-report-rows` (default 1) keeps that report minimal.

### Private-deal count

The result schema contains `sampled_private_deals`, currently `null`.
The product solver does not expose a retained private-deal sample count today.
The benchmark intentionally emits `null` instead of inferring or fabricating a
number.

### PLO4 river oracle and baseline (issue #280)

`test_plo4_river_oracle` is the correctness side. Small deterministic river
fixtures with 4-card private hands pin the Omaha rule (exactly two hole cards
plus three board cards) against an explicit 2+3 enumeration, check that
4-card hands take the documented showdown path for their size (the pairwise
fallback below 32 opponents, the blocker-aware PLO4 sweep at or above), and
cross-check blockers, legal reach
mass, win/tie/loss payouts and per-combo EV against an independent
enumeration. The heads-up river terminal is compared deal by deal on a
tractable fixture. Every fixture is exhaustive; nothing in that test is
sampled.

`tools/pe_plo4_river_bench.c` is the performance side. It evaluates the full
Cartesian product of two deterministic ranges (16, 128 and 512 combos per
player) on the checked-in `Ks9d4c2hTs` river board through the product
`pe_showdown_vector()`, which for 4-card hands is the pairwise fallback below
32 opponents and the blocker-aware PLO4 sweep at or above. The report records
whichever path ran, and the probe rejects a report whose path does not match the
range size it measured. Setup (range construction plus hand-strength
evaluation) and evaluation are timed separately:

```bash
cmake --build build --target pe-plo4-river-bench --parallel
python3 benchmarks/solver/plo4_river_probe.py \
  --bench build/tools/pe-plo4-river-bench \
  --repeat 2 \
  --output build/plo4-river-baseline.json
```

The emitted document is `pe-plo4-river-baseline/v1`. It carries the measured
wall clocks, the OS peak RSS high-water mark where available, and the reported
showdown path. The fingerprint hashes the per-combo values, so the
deterministic part is reproducible across runs and machines while the timings
are explicitly machine-specific evidence, not a CI speed gate.

The checked-in `benchmarks/baseline/pe_plo4_river.json` is one such
machine-specific artifact, alongside the other `benchmarks/baseline/` reports.

### PLO4 abstraction quality/memory comparison (issue #349)

`tools/pe_abstraction_policy_tradeoff.c` compares the existing identity and
lossless-suit policies through the versioned abstraction port. It uses fixed
seed weighted ranges of 32 combos per seat on a PLO4 river, and reports model
resident/serialized bytes, dense policy-table bytes, preprocessing time, and
exploitability from the exact original-game best-response certificate. The
abstract-response value is reported separately from the original-game value;
the two are not interchangeable. This bounded fixture measures the tradeoff
for its declared ranges and is not evidence for full-range PLO scalability.
The opt-in `--lossy` report also compares EHS and texture policies and
includes model provenance. See [versioned abstraction policies](../../docs/solver/abstraction-policies.md)
for the contract and scope.

```bash
cmake --build build --target pe-abstraction-policy-tradeoff --parallel
build/tools/pe-abstraction-policy-tradeoff
```

The output is newline-delimited JSON using
`pe-abstraction-policy-tradeoff/v1`. Seeds, ranges, and strategy construction
are fixed so mapping and quality fields are reproducible; timings remain
machine-specific measurements. The checked-in
`benchmarks/baseline/pe_abstraction_policy_tradeoff_macos_arm64.json` records
one Apple Silicon run: lossless suit mapping reduced buckets from 64 to 32,
policy-table bytes from 4,096 to 2,048, and combined model/table bytes from
5,000 to 2,824. Its certified original-game exploitability was 18.197 versus
18.052 chips per hand for identity. This is a result for the fixed fixture and
reference policy only; it does not establish a general quality or runtime
advantage, and does not satisfy full-range PLO memory/scaling evidence.

The allocation figure is a **net heap delta measured across the timed repetitions
and reported per evaluation** (blocks on macOS, bytes on glibc), so it does not
move when `--repetitions` changes. It is not a count of allocation calls, and
on platforms without a heap counter it is reported unavailable with the reason
instead of being inferred. `evaluated_pairs` counts the blocker-legal
hero/opponent pairs the pairwise fallback actually compares.

## CI policy

`.github/workflows/solver-benchmark-smoke.yml` builds only the product solver
and runs two complementary checks:

- the five-case cross-variant structural smoke twice at 64 iterations;
- a deterministic `holdem_flop` learning probe twice at 10,000 iterations;
- the bounded PLO4 river microbenchmark twice, whose deterministic fields and
  value fingerprints must match (wall clocks are recorded, not gated).

The job fails when:

- the solver exits non-zero;
- the requested iteration budget is not reached (a case may declare
  `expected_stop_cause` — for example `memory_budget` — to accept an early
  clean stop, but it must still respect the iteration cap it was given);
- the stop cause is not the one the case declared (`max_iterations` by
  default);
- the solver reports that the convergence block was not measured and the case
  did not declare an early stop (issue #249) — a declared early stop is the
  only thing that makes an unmeasured block expected;
- the solver timing markers are missing;
- no infoset is materialized;
- a required street is absent;
- an uncapped exhaustive report does not contain one normalized row per solver
  infoset;
- deterministic fingerprints/metrics differ between repetitions;
- the learning probe still contains zero non-uniform strategy rows;
- the PLO4 baseline is sampled, reports a showdown path that does not match its
  range size (pairwise below 32 opponents, PLO4 sweep at or above), or its value
  fingerprint changes between repetitions.

It does **not** gate on wall-clock speed because shared GitHub runners are not
performance-identical. Longer performance qualification remains a manual
benchmark run; the resulting JSON/CSV is suitable for storing machine-specific
baselines.

## Algorithms, schedules and time-to-target (issue #284)

Discounted CFR's fixed exponents are the control. The training-free schedules
of Zhang et al. (AAAI 2026) replace them per iteration:

    alpha(t) = 1 + 3 * min(t, n) / n
    beta(t)  = -1 - 2 * min(t, n) / n
    gamma(t) = G - 5 * min(t, n) / n       G = 15 or 30

`n` is the horizon (`--dcfr-horizon`, default 1000) and the parameters are
clamped at the horizon instead of extrapolated. Negative `beta` is legal under
these schedules; `alpha` and `gamma` stay non-negative. The product driver
exposes them as `--dcfr-schedule fixed|hs15|hs30` and records the choice in the
JSON report as `dcfr_schedule` / `dcfr_horizon`.

The campaign compares two independent axes on every spot:

* **algorithm** — the v3 presets the lane accepts: `cfr`, `cfr+`,
  `cfr+-chance`, `dcfr`;
* **DCFR schedule** — `fixed` (the control), `hs15`, `hs30`.

The probe labels them `cfr`, `cfr_plus`, `cfr_plus_chance`, `dcfr`, `dcfr_hs15`
and `dcfr_hs30`, and records which algorithm and which schedule produced each
row, so a row can never be read as a schedule-only comparison when it is not.

`pe-plo4-lane-a` is the lane A driver: it builds the selected one-street game
and hands it to the v3 vector solver under the requested preset and DCFR
schedule. River spots use the fixed five-card board. Turn spots enumerate the
48 unseen river candidates inside the terminal payoff; a candidate overlapping
either four-card hand has zero mass, and each compatible hand pair is
normalized over its 40 legal rivers. Every convergence measurement is an exact
best response of the declared game, so the report says `br_mode=exact` and
`guarantee=nash`; the `--target-mbb` value is expressed in chips per hand and
the driver converts it to the solver's vector-combo scale internally.

### The river spots

The probe carries five river spots and takes them by name:

| id | board | pot | stack | bet | character |
|---|---|---:|---:|---:|---|
| `k9_certified` | `Ks9d4c2hTs` | 63 | 68.5 | 63 | the spot certified by the #283 river oracle and BR work |
| `a7_dry` | `As7c5d3h2s` | 60 | 75 | 45 | rainbow, no straight or flush possible |
| `qj_wet` | `QhJhTh9c8d` | 72 | 90 | 72 | four to a straight, three hearts on board |
| `77_paired` | `7d7h2c2sKd` | 55 | 60 | 55 | double-paired board, few nut combinations |
| `t9_coordinated` | `Ts9s8d7d6h` | 80 | 100 | 60 | five-card straight on board, two flush suits |

`--list-spots` prints them, `--spot a7_dry,qj_wet` selects a subset (the
default is all of them), and the document keeps the geometry of every selected
spot in `spots`, so a summary row is never separated from the game it measured.
Each spot is a fixed heads-up river decision with one bet size, 512 combos per
range by default, and the same 2-chip big blind everywhere.

### PLO4 turn spots (#306)

The probe also carries five four-card turn prefixes. The betting geometry is
matched to its river baseline; the terminal evaluates the river chance exactly
for each legal private-hand pair.

| id | turn board | pot | stack | bet | river baseline |
|---|---|---:|---:|---:|---|
| `k9_certified_turn` | `Ks9d4c2h` | 63 | 68.5 | 63 | `k9_certified` |
| `a7_dry_turn` | `As7c5d3h` | 60 | 75 | 45 | `a7_dry` |
| `qj_wet_turn` | `QhJhTh9c` | 72 | 90 | 72 | `qj_wet` |
| `77_paired_turn` | `7d7h2c2s` | 55 | 60 | 55 | `77_paired` |
| `t9_coordinated_turn` | `Ts9s8d7d` | 80 | 100 | 60 | `t9_coordinated` |

Select them with `--spot k9_certified_turn,qj_wet_turn` or include them in
`--spot all`. `--list-spots` prints each spot's street, geometry, and matching
river baseline. Each run records `chance.mode=enumerated`, 48 candidates at
weight `1/48`, and 40 legal runouts per compatible private-hand pair. Turn
reports also derive `terminal_river_evaluations` from the exact number of
player-specific showdown sweeps and 48 candidate rivers. Fold terminal batches
are excluded. These counts make the added terminal work visible alongside the
terminal batch/slot counts.

The artifact's `turn_river_cost_comparison.ratios` compares solve milliseconds
per iteration, best-response seconds per certification, and peak RSS with the
committed river baseline. Each run's best-response time is normalized by its
`timing.checkpoints` count before the medians are compared, since the campaigns
use different certification intervals. The per-run measurement counts and
paired river spot are retained beside each ratio.

The committed turn campaign is
`benchmarks/baseline/pe_plo4_time_to_target_turn_spots.json`: five turn spots,
512 sampled combos per range to match the river baseline, 80 iterations, two
seeds, and the `cfr`, `cfr+`, and `dcfr` runs. `cfr+-chance` is retained in
`methods.unavailable` with the missing `PE_CAP_DIRECT_CHANCE_SAMPLING`
capability. This campaign reports `methods_are_inert=false` and
`seeds_are_inert=false`; checkpoints are omitted while run metrics and turn to
river ratios remain in the artifact.

### The algorithm axis

`plo4_time_to_target.py` measures time-to-target exploitability with that
driver, holding the spot, the ranges, the bet size and the best-response
evaluator constant:

    python3 benchmarks/solver/plo4_time_to_target.py \
        --solver build/local/tools/pe-plo4-lane-a \
        --spot all --targets 1000,500,250 --combos 512 --seeds 11,23,37 \
        --output build/plo4-time-to-target.json

Each run records wall-clock seconds, the exploitability and measurement
iteration, the best-response mode and guarantee (`br_mode`, `guarantee`), the
resolved precision, the seed, and the stopping reason (`target_reached`,
`iteration_budget`, or `incomplete`) derived from the driver's own progress
flags. It also records the cost side: the solver-managed storage bytes and
infosets, and the process peak RSS where the platform exposes one.

The JSON keeps every run plus `summary[spot][method][target]` medians and
spreads. A target counts as reached only when every seed reached it; unreached
targets have no time and are marked in the Markdown table, and one section is
rendered per spot. An exact measurement is a measured value, not an estimate.
The table carries the two components of the crossing time — `solve s` (regret
updates) and `BR s` (the exact best-response certification) — plus the peak
RSS, so a method cannot look faster merely by being certified less often. The
certification cost is read from the bracket's first below-target checkpoint,
not from the whole process lifetime.

### Cross-backend execution matrix (#627)

Add `--matrix` to compare algorithms, backends, SIMD kernels, threads and
storage precisions on a fixed river game and export a versioned per-cell
report (`pe-plo4-cross-backend-matrix/v1`).  The matrix always adds the CPU
FP64 scalar single-thread reference per group, records unsupported backends
and ISAs with a reason, rejects forced fallback and precision changes, freezes
an average profile for each measured cell and evaluates it with independent
CPU FP64 `pe-plo4-certify`.  Only cells that reach the target, pass the
predeclared #355 parity tolerance, keep the same tree/range hashes, stay under
the #285 memory gate and vary at most one acceleration axis are ranked by
median certified end-to-end time.  Warm-ups, repeats, dispersion, separate
dense-kernel throughput and excluded-cell reasons stay in the report; timings
are not blocking CI thresholds.

```sh
python3 benchmarks/solver/plo4_time_to_target.py --matrix \
  --solver build/tools/pe-plo4-lane-a \
  --certify build/tools/pe-plo4-certify \
  --spot k9_certified --methods cfr,cfr_plus,dcfr,dcfr_hs15,dcfr_hs30 \
  --backends cpu_ref,metal --simd-kernels scalar,neon,avx2,avx512 \
  --precisions f64,f32,fixed16 --widths 8 --targets 3000 \
  --iterations 128 --interval 16 --warmups 1 --repeats 3 \
  --compute-bench build/bin/bench_pe_compute \
  --output build/plo4-cross-backend-matrix.json
```

See `docs/cfr/guides/plo4_cross_backend_matrix.md` for the CLI axes, refusal
reasons, published same-host reports under `docs/cfr/research/` and the CPU-only
contract checks.

### Method availability

A preset is not always applicable to every spot. `cfr+-chance` resolves to the
`PE_TRAVERSAL_CHANCE_VECTOR` traversal and requires
`PE_CAP_DIRECT_CHANCE_SAMPLING`. A river has no chance node left. A turn's
48-card runout is currently folded into the exact terminal operator, so the
PLO4 certification adapter exposes no direct chance node to the vector
traversal. The report records that exact missing capability in
`methods.unavailable[spot][cfr_plus_chance]`; other turn presets still run
against the exact runout-weighted terminal values. The chance mode is named in
every run so deterministic river enumeration is not confused with an inert
sample stream.

The probe does not abort the campaign and does not silently drop the method. A
two-iteration preflight runs every (spot, method) pair first; a pair the driver
refuses is recorded under `methods.unavailable[spot][method]` with the driver's
own message, printed to stderr, and excluded from that spot's summary. The rest
of the campaign runs, and the document states which comparisons were possible
and which were refused, rather than presenting a four-way comparison that
silently measured three.

### Diagnostics

Four flags keep the tables honest:

* `diagnostics.methods_are_inert` — true when every available method produced
  the same measurement at the same iteration. The probe then exits non-zero: a
  driver that applies one update rule regardless of the preset cannot publish
  identical rows as an algorithm comparison.
* `diagnostics.identical_method_groups` — the methods that agreed on **every
  seed**, compared over the whole per-seed vector rather than a rounded median.
  Two presets that share an update rule on a spot without chance nodes are
  expected here; identical rows across every method are not.
* `diagnostics.seeds_are_inert` — true when a sampled range reports one
  measurement for every seed, which means `--seed` never reached the range
  sample. The probe then exits non-zero as well.
* `diagnostics.stalled_runs` — the runs whose wall clock exceeded the time the
  solver reported for itself (`timing.elapsed_seconds`) by more than 0.5 s,
  with the spot, method, seed, target and the computed overhead. The probe then
  exits non-zero: one pass of the target campaign was discarded for exactly
  this (a 2-second stall on a 2.4-second run), and the guard exists so such a
  pass can no longer be committed. `diagnostics.max_process_overhead_seconds`
  reports the worst discrepancy, which stayed below 0.02 s in both published
  baselines.

### Comparability

`--seed` seeds both the solver and the range sample: a partial range is drawn
from that stream, while a range equal to the legal four-card hands is enumerated
and therefore seed-independent. The lane A report says which one ran
(`range_mode`), so the two cases cannot be confused.

The seed determines the sampled game itself, not only the solver's own stream.
A lane A run with a different `--seed` is a different spot, so:

- numbers produced before the seed reached the range sample are **not
  comparable** with runs from this revision (they measured one game five times,
  with a zero spread that was an artefact);
- methods and schedules must be compared **paired by seed**: seed 11 of one
  method and seed 11 of another solve the same sampled ranges, while seed 11
  against seed 23 compares two different games;
- a per-seed spread is game variance, not solver noise, so it belongs beside the
  median rather than being averaged away.

### Checkpoint evidence

The lane A report carries a `checkpoints` array, one entry per exact-BR
measurement with `elapsed_seconds`, `solve_seconds` (regret updates), and
`br_seconds` (that measurement), plus a `timing` summary. Every checkpoint also
records the exponents the requested schedule resolved at that iteration
(`alpha`, `beta`, `gamma`), so the report holds the parameter trajectory, not
only the schedule's name; the root repeats the last checkpoint's parameters as
`dcfr_params` together with the iteration they describe. `precision` and
`peak_rss_bytes` sit beside them (a null peak RSS means the platform has no such
counter, never a guess). The probe derives `target_bracket` from those
checkpoints for every run: the last checkpoint above the target and the first
one at or below it. The exact crossing time between those two measurements is
not interpolated, so the bracket is the honest resolution of the configured
interval; the summary also reports the median checkpoint time, its solve/BR
split, and the iteration to the first below-target measurement.

Each run and checkpoint reports cumulative `terminal_value_batches`,
`terminal_value_slots`, and `terminal_showdown_batches`. A terminal batch is one
invocation of the PLO4 terminal-value adapter; slots count player/combo values
materialized by that invocation. Showdown batches count player-specific sweeps
and exclude folds. The counts include terminal work during solver traversal and
exact best-response certification, and are scoped to the declared sampled or
enumerated ranges. Turn runs derive river-terminal evaluation counts from actual
showdown sweeps and their 48-candidate chance enumeration.

The probe writes its per-run solver reports into a temporary directory, so
pointing `--output` at `benchmarks/baseline/` does not litter the repository
with one JSON per run.

### Fixed horizon

For a fixed-horizon comparison that ignores target stopping, run:

```bash
python3 benchmarks/solver/plo4_time_to_target.py \
  --fixed-horizon --iterations 160 --interval 10 \
  --seeds 11,23,37 --output build/plo4-fixed-horizon.json
```

This report has `campaign_mode=fixed-horizon` and a per-spot, per-method summary
of final exploitability, solve per iteration excluding best responses, and the
separate BR cost. `--iterations` must be a multiple of `--interval` so the final
checkpoint is exactly at the horizon. Use the per-iteration fields for a
common-iteration comparison across methods; its wall times are not directly
comparable with target-stopped runs that stop earlier.

The v14 report also derives predeclared 0.1%, 0.05% and 0.01% initial-pot
targets from fixed-horizon checkpoints. It retains censored runs and
separates solve, BR and process times. See the bounded
[issue #284 experiment](experiments/issue284_plo4_river_arm64_20261229.md)
for the command, measured coverage and scope.

`benchmarks/baseline/pe_plo4_time_to_target_spots.json` is one such
fixed-horizon campaign across all five spots (Apple M5, 512 combos, 160
iterations, interval 10, seeds 11,23,37) written with `--omit-checkpoints`, so
it keeps the summary, the per-run metrics and the diagnostics without the
checkpoint traces per run. The document states the omission as
`checkpoints_omitted`:

```
python3 benchmarks/solver/plo4_time_to_target.py \
  --spot all --fixed-horizon --iterations 160 --interval 10 \
  --seeds 11,23,37 --omit-checkpoints \
  --output benchmarks/baseline/pe_plo4_time_to_target_spots.json
```

Its geometry, trajectories and exploitability definition are reproducible from
that command (omit the flag to get the full checkpoint traces back); its wall
clocks and peak RSS are evidence from that machine, not a CI speed gate, which
is why the campaign stays out of the smoke job's pass criteria. The previous
single-spot artifact, `pe_plo4_time_to_target_fixed_horizon.json`, was replaced
by this one: it described the schema before the spot and algorithm axes existed,
and the certified spot is now the `k9_certified` row of the new document.

### What the campaign shows

At 160 iterations and interval 10, paired by seed (medians over seeds 11, 23
and 37), the exact exploitability in mbb/game is:

| spot | `cfr` | `cfr+` | `dcfr` | `dcfr_hs15` | `dcfr_hs30` |
|---|---:|---:|---:|---:|---:|
| `k9_certified` | 191.2 | 78.0 | 248.6 | 257.3 | 223.4 |
| `a7_dry` | 132.1 | 52.6 | 192.9 | 182.1 | 153.7 |
| `qj_wet` | 237.9 | 79.6 | 274.7 | 278.5 | 236.7 |
| `77_paired` | 164.0 | 76.0 | 231.7 | 239.7 | 209.7 |
| `t9_coordinated` | 143.4 | 48.7 | 212.6 | 201.6 | 166.4 |

- `cfr+` is the strongest update on all five spots (49-80 mbb/game), well ahead
  of `cfr` (132-238) and of every DCFR schedule.
- `dcfr_hs30` beats fixed-exponent DCFR on all five spots, by 9% to 22% after
  the same 160 iterations.
- `dcfr_hs15` beats fixed DCFR on two of five spots (`a7_dry`,
  `t9_coordinated`) and loses on the other three, so a shorter horizon is not a
  safer default here.
- `cfr+-chance` was refused on all five spots, so this table compares three
  algorithms, not four; the refusal is recorded per spot rather than dropped.

Solve time stays at 12.8-14.7 ms/iteration and peak RSS at 3.8-4.1 MiB on every
spot and method, so the differences above are update quality at a comparable
per-iteration cost, not a cost difference.


### Time-to-target artifact

`benchmarks/baseline/pe_plo4_time_to_target_targets.json` is the second
artifact: the same five spots measured against targets instead of a horizon,
300-iteration cap, interval 10, seeds 11,23,37, written with
`--omit-checkpoints`:

```
python3 benchmarks/solver/plo4_time_to_target.py \
  --spot all --targets 1000,500,250 --iterations 300 --interval 10 \
  --seeds 11,23,37 --omit-checkpoints \
  --output benchmarks/baseline/pe_plo4_time_to_target_targets.json
```

Median seconds to 250 mbb/game, per spot:

| spot | `cfr` | `cfr+` | `dcfr` | `dcfr_hs15` | `dcfr_hs30` |
|---|---:|---:|---:|---:|---:|
| `k9_certified` | 1.85 | 1.15 | 2.61 | 2.77 | 2.41 |
| `a7_dry` | 1.28 | 1.26 | 2.20 | 2.22 | 1.83 |
| `qj_wet` | 2.67 | 1.56 | 3.08 | 3.10 | 2.69 |
| `77_paired` | 2.88 | 2.32 | 3.40 | 2.62 | 2.32 |
| `t9_coordinated` | 1.48 | 1.01 | 2.39 | 2.50 | 2.11 |

All 75 (spot, method, target) cells were reached on every seed, so nothing is
marked unreached. At 1000 mbb/game every method finishes inside 0.31-0.75 s, so
the ordering only becomes meaningful as the target tightens. `cfr+` is fastest
to 250 on all five spots (1.01-2.32 s, against 2.20-3.40 s for fixed `dcfr`);
`dcfr_hs30` beats fixed `dcfr` on all five (8-32% faster), while `dcfr_hs15`
wins only one spot.

The two artifacts answer different questions and neither substitutes for the
other: the fixed-horizon document compares update quality after the same
number of iterations, the target document compares wall-clock time to a
quality bar. Both are machine-specific evidence from the same machine and
the same seeds, so their rows can be read side by side.

`check_lane_a_schedules.py` is the direct guard: it runs `pe-plo4-lane-a` with
`fixed` and `hs30` on the same spot at two checkpoints, requires `br_mode=exact`
and `guarantee=nash` on every report, requires finite recorded parameters that
agree between the last checkpoint and the report root, and fails unless
exploitability or the best-response gaps differ at at least one checkpoint. It
fails separately when the two schedules recorded identical parameter
trajectories, so a driver that labels the schedule without resolving it cannot
pass.

`pe-plo4-lane-a --help` lists the spot overrides (`--board`, `--pot`,
`--stack`, `--bet-size`, `--combos`, `--first-to-act`, `--dcfr-schedule`,
`--dcfr-horizon`, `--algorithm`).

### Predictive CFR+ at 512 combos

The two reports below extend the predictive comparison from #339/#340 to the
five fixed PLO4 river spots used above, with 512 sampled combos per player's
range, three paired seeds (11, 23, 37), and an exact best response on each
sampled game. `exact` here describes the BR calculation for the declared 512
combos; these runs do not certify the full 178,365-combo range.

The fixed-horizon report uses 160 iterations and compares CFR+ with PCFR+,
HS-PCFR+(15/30), and PDCFR+:

```bash
python3 benchmarks/solver/plo4_time_to_target.py \
  --spot all \
  --methods cfr_plus,pcfr_plus,hs_pcfr_plus_15,hs_pcfr_plus_30,pdcfr_plus \
  --baseline-method cfr_plus --fixed-horizon --iterations 160 --interval 10 \
  --seeds 11,23,37 --combos 512 --omit-checkpoints \
  --output benchmarks/baseline/pe_plo4_predictive_512_fixed.json
```

Median exploitability in mbb/game after 160 iterations:

| spot | CFR+ | PCFR+ | HS-PCFR+15 | HS-PCFR+30 | PDCFR+ |
|---|---:|---:|---:|---:|---:|
| `k9_certified` | 78.027 | 9.180 | 10.222 | 10.101 | 8.179 |
| `a7_dry` | 52.614 | 4.796 | 4.896 | 4.857 | 3.965 |
| `qj_wet` | 79.629 | 7.144 | 8.261 | 8.284 | 6.187 |
| `77_paired` | 75.955 | 8.325 | 11.816 | 11.666 | 8.336 |
| `t9_coordinated` | 48.745 | 5.478 | 6.091 | 6.225 | 4.486 |

All predictive variants beat CFR+ on all five sampled spots at this horizon.
HS-PCFR+15/30 take about the same solve time per iteration as CFR+ (13.3-14.4
vs 13.6 ms here); PCFR+ and PDCFR+ take 22.3-23.2 ms. Their solver-managed
state is 132,176 bytes versus 66,608 bytes for CFR+. Peak RSS remains between
3.7 and 4.3 MiB. This is a fixed-iteration quality result, not a claim that
predictive methods win at every stopping target.

The K9 target report uses 300 iterations maximum and measures pot-normalized
targets of approximately 0.10%, 0.05%, and 0.01% (32, 16, and 4 mbb/game for a
63-chip pot and 2-chip big blind):

```bash
python3 benchmarks/solver/plo4_time_to_target.py \
  --spot k9_certified \
  --methods cfr_plus,pcfr_plus,hs_pcfr_plus_15,hs_pcfr_plus_30,pdcfr_plus \
  --targets 32,16,4 --iterations 300 --interval 10 \
  --seeds 11,23,37 --combos 512 --omit-checkpoints \
  --output benchmarks/baseline/pe_plo4_predictive_512_k9_targets.json
```

| target | CFR+ | PCFR+ | HS-PCFR+15 | HS-PCFR+30 | PDCFR+ |
|---:|---:|---:|---:|---:|---:|
| 32 mbb/game | 3/3, 4.554 s | 3/3, 1.806 s | 3/3, 1.326 s | 3/3, 1.335 s | 3/3, 1.820 s |
| 16 mbb/game | 0/3 | 3/3, 2.804 s | 3/3, 1.969 s | 3/3, 1.964 s | 3/3, 2.631 s |
| 4 mbb/game | 0/3 | 3/3, 7.239 s | 2/3, 4.867 s | 2/3, 4.824 s | 2/3, 6.567 s |

For partially reached targets, the time is the median among reached seeds and
the reached count stays visible. Every target crossing is bracketed by exact BR
checkpoints; solver time and BR certification time are reported separately.
The paired seeds compare the same sampled range across methods, while the
spread across seeds also includes variation between sampled ranges.

### HydraSolver board-matched spots (opt-in)

`--spot hydra` selects three opt-in river spots on the boards HydraSolver
publishes for its heads-up PLO4 proof (`hydra_a_k9632`, `hydra_b_qj843`,
`hydra_c_t9872`), at its 20 bb pot and 80 bb behind. `all` does not include
them, so the checked-in campaigns keep their spot set. Only the board, pot and
stack match Hydra: lane A still offers one pot-sized bet over a seeded uniform
range sample, while Hydra's tree has half-pot/pot bets with raises to all-in
and unpublished top-% ranges. `hydra_plo4_comparison.py` turns a
`--fixed-horizon` campaign over these spots into exploitability at Hydra's
100/250/500/1,000 iteration counts and the time to 0.1%, 0.01% and 0.005% of
the pot, with `comparable: false` and the list of unmatched dimensions. The
measurements, the gap analysis and what a matched comparison still needs are in
[hydra_plo4_river_comparison.md](../../docs/cfr/research/hydra_plo4_river_comparison.md).
### Wide weighted PLO4 river checkpoints

The [19,000-combo campaign](../../docs/cfr/research/issue284_wide_weighted.md)
records independently certified checkpoints, complete ranges and separate solve
and verification costs for CFR, DCFR and HS-DCFR(30).

The synthetic preflop `assess_continuation_transfer(..., include_best_response=True)` option computes an exact focal
best response against the frozen opponents using information-set
counterfactual reach and backward induction. It reports gains over native
and transferred policies and action values under optimal continuation.
The calculation requires opponent policies on counterfactual branches.
These local action values and one player's gain do not establish NashConv.

## Optional river preflight admission for batch campaigns

The batch orchestrator can reserve CPU memory for the explicit-range PLO4
lane A river adapter. Set `max_total_host_bytes` in the campaign and supply a
`river_preflight` object for every job with a `report` path relative to the
campaign and the report file's SHA-256 in `sha256`. Pin each job's `job_id`
and use `river_batch_job.command_for(config)` for the command. Store the same
configuration under `solver.parameters.river_job`. The configuration contains
the absolute lane A binary path and its `binary_sha256`, the complete inline
option list in `options`, `game_sha256` from the canonical game manifest,
the native `estimate_hash`, `host_bytes` from `host_peak_bytes`,
`report_sha256`, and the target in `target_mbb`.

Generate the report with the same options and `--preflight-only
--preflight-profile`. The latter charges the frozen strategy exported by the
adapter. The game manifest must declare variant `plo4`, the river board as
cards, equal stacks, pot, first actor, and explicit weighted hands matching
the options. Use one thread and `max_iterations` as the stop cause. The
manifest's action-tree artifact must be the native
`pe-plo4-river-tree/v1` export with the same tree hash as the preflight.
The adapter checks the binary and reruns the pinned preflight before solving.
The orchestrator validates the command and game bindings and reserves
`host_peak_bytes` until the job finishes. Reports include the reservation
and peak reserved bytes. The verifier remains responsible for independent
quality certification.

This is admission based on estimates. Include application, verifier and
worker overhead in the declared additional allocations where appropriate and
allow headroom for the orchestrator and other processes. Runtime solver memory
guards remain necessary. Other solvers, sampled traversal and GPU jobs are
unsupported by this admission path. Campaigns without a host limit retain
their existing scheduling behavior. With host admission enabled, the scheduler
starts the oldest pending job that fits both remaining budgets. A smaller job
can therefore run while an earlier job waits. Each attempt uses a snapshot of
its validated command spec.
