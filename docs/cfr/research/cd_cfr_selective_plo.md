# Selective counterfactual traversal on PLO4 rivers

This #356 experiment compares uniform CFR updates with a selective update
prototype on the five bounded river fixtures described in
[the earlier campaign](cd_cfr_plo_rivers.md). Each selected information set
visits only compatible private deals indexed for that set. A deal can be
visited more than once when several of its information sets are selected.
The uniform implementation visits each deal once and computes all four
updates. Pair visits count these loop iterations.

The scheduler receives a conservative local interval from the payoff range.
Its priority is the last observed local gain divided by a compatible-deal
cost proxy. This priority is heuristic and may be stale. The native
scheduler prioritizes initial coverage and promotes items after eight epochs.
The threshold is not a hard service deadline when several items compete for
the same batch. Current runs report the first full-coverage epoch, minimum
visits and a conservative service-wait bound. For fixed capacity and current
local certificates, the bound is the initial coverage allowance
`ceil(items * minimum_visits / batch)` plus the overdue threshold and
`ceil(items / batch)` rounds. Overdue items are ordered oldest first.
Runs reject a wait exceeding this bound. A short run can end before full
coverage, in which case the first full-coverage epoch is null.
Average policies are accumulated every round with own reach. Independent
rational best responses certify the frozen average at each checkpoint.
The best snapshot is replayed at termination, including on a time limit.
No convergence guarantee is claimed for selective updates.

## Results

The [8-hand report](../../../benchmarks/baseline/pe_cd_cfr_selective_plo_macos_arm64.json.gz)
uses 400 rounds and four selected information sets per round. Across five
spots and three repetitions, both methods reached the 5% and 2% pot targets
in all 15 pairs. Median paired uniform/selective time ratios were 0.39x and
0.38x. Neither method reached 1% in any pair.

The [64-hand report](../../../benchmarks/baseline/pe_cd_cfr_selective_plo_64_macos_arm64.json.gz)
uses 80 rounds and 32 selected information sets. Selective traversal used
half as many pair visits as uniform traversal. Only three of 15 pairs reached
the 5% target in both modes, with a median ratio of about 0.53x among those
three. The 2% and 1% targets were censored in all pairs. Neither campaign
passes the provisional 20% time reduction gate. No production default changes.

Target times include per-run setup, scheduling, averaging and certification
through the first qualifying checkpoint. Shared fixture generation is excluded.
The reports include per-run timing components, update counts, visits, frozen
policies, checkpoint gaps and censored targets. Process peak RSS covers the
whole campaign, including fixture construction, and cannot be attributed to
one method. Results apply to these synthetic finite ranges and this host.

## Reproduce and replay

Build `poker_solver` and supply its shared library to the commands below.
Output paths must be new.

```sh
python3 -m research.cd_cfr.selective_plo --library /path/to/libpoker_solver.dylib \
  --rounds 400 --hands 8 --batch 4 --interval 20 --repeats 3 --output /tmp/selective-8.json.gz
python3 -m research.cd_cfr.selective_plo --library /path/to/libpoker_solver.dylib \
  --rounds 80 --hands 64 --batch 32 --interval 20 --repeats 3 --output /tmp/selective-64.json.gz
python3 -m unittest research.cd_cfr.test_selective_plo
```

Set `PE_CD_CFR_LIBRARY` to the same library to include native scheduler tests.
The recorded-policy test independently recomputes all saved best responses.

## Replay selective campaign reports

The selective campaigns can also be checked without the native scheduler.
The replay verifies the saved best policy against the independent rational
response oracle, checks game and snapshot identities, and validates update
counts, pair visits, checkpoint ordering and target summaries.

```sh
python3 -m research.cd_cfr.replay_selective_plo \
  benchmarks/baseline/pe_cd_cfr_selective_plo_macos_arm64.json.gz
python3 -m research.cd_cfr.replay_selective_plo \
  benchmarks/baseline/pe_cd_cfr_selective_plo_64_macos_arm64.json.gz
python3 -m unittest research.cd_cfr.test_replay_selective_plo
```

Both reports contain 30 saved policies. Historical checkpoint policies are
unavailable for replay, and elapsed times and scheduler decisions are not
independently verified by this command.

## Comparison with the existing priority scheduler

The [historical 64-hand comparison](../../../benchmarks/baseline/pe_cd_cfr_uncertainty_plo_64_macos_arm64.json.gz)
adds the native #258 scheduler alongside uniform and CD-CFR. The historical
report uses the last observed absolute action-value gap. The current runner
measures all gaps under the current policy before ordering and charges that
traversal to the gap-priority method. It uses the scheduler's assumed standard
error of 1. No sampling variance is estimated. Its coverage floor is one visit
and its aging interval is eight rounds. Aging promotes buckets and does not
guarantee a maximum wait.
All three methods use the same game, update and averaging rules, checkpoints,
and independent rational best-response certificate. The selective methods
update 32 of 256 information sets per round. Method order rotates by repeat.

On macOS ARM64, five spots and three repeats, the 5% pot target was reached
in 15/15 uniform runs, 3/15 CD-CFR runs and 0/15 gap-priority runs. No paired
gap-priority/CD-CFR speed ratio is available. At 2%, uniform reached 6/15 and
both selective methods reached 0/15. At 1%, none reached the target. The
provisional speed gate remains unpassed. These are bounded synthetic games and
the gap fallback does not test a variance-estimating sampler.

Current summaries also require no regression in the independently measured
final best NashConv against the paired baseline. Historical timings and
priorities describe the original runner and cannot establish the new gate.
The [v2 comparison](../../../benchmarks/baseline/pe_cd_cfr_uncertainty_plo_64_current_v2.json.gz)
reruns all three methods with current-policy gaps. At the 5% target, CD-CFR's
final best gap was worse than uniform in 15/15 pairs. No gate passed.

To reproduce, build the shared solver and run the following commands. The
output path must be new.

```sh
export PE_CD_CFR_LIBRARY=/path/to/libpoker_solver.dylib
python3 -m unittest research.cd_cfr.test_compare_uncertainty_plo
python3 -m research.cd_cfr.compare_uncertainty_plo \
  --library "$PE_CD_CFR_LIBRARY" --output /tmp/compare-uncertainty-64.json.gz
```

The archived run used a small shared library built from `work_priority.c`,
`cd_cfr_scheduler.c` and `online_stats.c` with the repository include directory.
The report pins the binary and source hashes. Timings include scheduling,
traversal, averaging and certification. Shared fixture generation is excluded.

Replay the v2 comparison without a native library or retraining.

```sh
python3 -m research.cd_cfr.replay_uncertainty_plo \
  benchmarks/baseline/pe_cd_cfr_uncertainty_plo_64_current_v2.json.gz
python3 -m unittest research.cd_cfr.test_replay_uncertainty_plo
```

The replay verifies all 45 saved policies against the rational response
oracle, checks update and pair counts, and recomputes paired target ratios
and quality gates. It reports source hash changes. The recorded `kuhn_campaign.py`
hash predates the native-library loading change. Use `--strict-source` to
reject any source drift. Historical checkpoint policies and elapsed times
cannot be independently reconstructed from this archive.

## Ablation quality gate

New `cd-cfr-plo-ablations/v2` reports also require no regression in the best
certified NashConv for any paired repetition against uniform traversal. Each
target reports the speed-only decision, number of quality comparisons and
regressions, and the combined gate. The quality comparison uses the exact
rational values of the retained policies. Historical v1 reports retain their
speed-only gate. Evaluate them under the new rule by calling
`research.cd_cfr.plo_ablations.summarize` on the recorded spots and repeat
count. The archived reports remain unchanged.
