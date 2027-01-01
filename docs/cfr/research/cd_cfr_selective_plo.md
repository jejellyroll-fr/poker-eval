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
scheduler enforces initial coverage and an eight-epoch maximum wait.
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
