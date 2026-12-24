# CI performance baseline

Measured state of GitHub Actions at commit `95ab199a`, before any optimisation.
Later changes must be compared with these figures using the same tool and the
same definitions.

## Reproduce

```sh
python3 scripts/ci/analyze_actions.py fetch --repo jejellyroll-fr/poker-eval \
  --out ci-telemetry --since 2026-12-15 --until 2026-12-23 \
  --green 40 --cancelled 12 --failed 5 --push 10 --schedule 3 \
  --branch codex/555-v21-native-combo-policy-composer \
  --branch codex/555-v21-combo-profile-bridge --annotations 1 --max-calls 2500
python3 scripts/ci/analyze_actions.py analyze --data ci-telemetry \
  --json report.json --markdown report.md
python3 -m unittest discover -s scripts/ci/tests -p 'test_analyze_actions*.py'
```

`fetch` needs an authenticated `gh` (about 1,100 API calls for the sample above).
`analyze` is offline. GitHub deletes old runs and the two branches may be
deleted, so keep the fetched directory with any comparison made against it.

## Method

- Sample: 974 runs, 94 sets. A set is every run for one head SHA and one event.
- Pull-request candidates were drawn evenly across 15-23 December from the
  `CI Pipeline` runs that succeeded (40), were cancelled (12) or failed (5), plus
  every run of the two stacked branches of pull requests #739 and #740. Sets are
  classified afterwards from all their runs. This is a stratified sample, not a
  random one: do not read the class proportions as rates of the repository.
- The workflow layout was the same for the whole window (32 runnable jobs).
- A job with no runner is not compute time. A skipped job is counted apart.
- Runner-minutes are raw wall-clock minutes, with no billing multiplier.
- p95 is nearest-rank and given only when n >= 20.
- Step categories come from an explicit table in the tool. Some steps build and
  test in one command and are reported as `mixed`: the compute benchmark guard,
  the cross-module build and run, cibuildwheel, the FreeBSD VM, the mutation
  campaign and the release builds. Their compile and test times cannot be
  separated.

## What a pull request runs

23 workflow files. A stacked pull request (base is not `master`) with no
path-filtered change runs 11 workflows and 32 runnable jobs.

| Workflow | Runnable jobs | macOS Intel | Also on push to master | Concurrency |
|---|---|---|---|---|
| `ci.yml` | 7 (2 more skipped) | 1 | yes, plus weekly | none |
| `cmake.yml` | 5 | 1 | yes | none |
| `release-check.yml` | 3 | 1 | weekly | per ref |
| `gui-build.yml` | 3 | 1 | yes | none |
| `infra-sanitizers.yml` | 3 | 0 | yes | none |
| `install-test.yml` | 3 | 1 | yes | none |
| `examples-build.yml` | 2 | 1 | yes | none |
| `gpu-build.yml` | 2 | 1 | yes | none |
| `install-test-static.yml` | 2 | 1 | yes | none |
| `gpu-cuda-build.yml` | 1 | 0 | yes | none |
| `licensing-inventory.yml` | 1 | 0 | every branch push | none |
| **Total** | **32** (20 Linux x64, 1 Linux arm64, 3 Windows, 8 macOS Intel) | **8** | | |

No job has `needs:` in these workflows; `release.yml` is the only one with a
dependency (`attach-release-sboms`).

Conditional on the change or the pull request:

| Workflow | Condition | Jobs |
|---|---|---|
| `macos-arm64.yml` | pull request into `master`/`development`; skipped without the label | 3 |
| `omaha-turn-regression.yml`, `solver-benchmark-smoke.yml`, `solver-oracle-mutations.yml` | paths | 1 each |
| `sequence-form.yml`, `arm64-stall-check-tests.yml` | paths | 1 each |
| `research-image-sbom.yml` | paths | 4 |

Not triggered by a pull request: `release.yml`, `cmake-extended.yml`,
`plo4-certification-docs.yml`, `macos-arm64-stall-check.yml`,
`macos-arm64-capacity-rerun.yml`.

`licensing-inventory.yml` has an unfiltered `push:`, so a branch with an open
pull request runs it twice for each commit.

## Measured baseline: pull requests

Three views of the same window, because queueing changes the picture completely.
All values are medians unless said otherwise; times are in minutes.

| Indicator | All green (n=19) | Required checks green (n=44) | Required green, something else not (n=25) |
|---|---|---|---|
| Workflows per set | 12 | 12 | 12 |
| Runnable jobs per set | 32 | 32 (max 35) | 32 |
| Runner-minutes | 145.9 (132-159) | 142.1, p95 158.7 | 129.4 |
| Time to the seven required checks | 13.8 (n=18) | 29.1, p95 343 (n=43) | 79.5, p95 393 |
| Set duration | 70.0 (n=18) | 127.5, p95 846 (n=43) | 395, p95 846 |

The third column is a subset of the second. "All green" sets ran when runners
were free: it is the best case, not the usual one.

Runner-minutes by OS, all-green sets (medians, so they do not add up exactly):
macOS Intel 62.3, Linux x64 56.4, Windows 19.1, Linux arm64 8.2.

Mean minutes per all-green set by step category: test 53.6, build 37.8,
install 31.9, mixed 8.6, configure 7.1, setup 4.3. About 30 of the 32 jobs
compile something from source.

A push to `master` costs more: 217.9 runner-minutes (n=4), because the `slow`
tests and the macOS arm64 legs run there.

### Required checks and critical path

The seven jobs are independent, so the time to all of them is the largest
queue + execution. Execution medians for successful jobs:

| Required check | Execution | of which build | of which test |
|---|---|---|---|
| Windows MinGW | 10.9 | 4.7 | 4.1 |
| Native Tests (ubuntu-24.04-arm) | 10.4 | 0.5 | 9.7 |
| ASan + UBSan (full suite) | 8.7 | 0.7 | 7.6 |
| Windows MSVC | 8.4 | 3.1 | 4.6 |
| Release Build & Tests | 5.9 | 1.7 | 3.0 (+1.2 mixed) |
| Linux GCC | 4.9 | 1.4 | 3.0 |
| Linux Clang | 4.9 | 0.8 | 3.3 |

ASan + UBSan finished last most often (22 of 43 sets), then Release Build &
Tests (11) and Windows MinGW (7). For the last check to finish, the median
queue was 21.9 minutes and the median execution 9.2. In the congested column
above the queue of the last check was 67.6 minutes against 9.3 of execution.
**Under load, queueing and not execution sets the feedback time.**

### Most expensive steps

| Step (successful jobs) | n | median | p95 | max |
|---|---|---|---|---|
| GUI, macOS Intel: `brew install sdl2` | 51 | 27.1 | 46.3 | 48.4 |
| Native Tests (macos-15-intel): test | 54 | 14.6 | 27.7 | 29.3 |
| Native Tests (ubuntu-24.04-arm): test | 61 | 9.7 | 22.4 | 22.8 |
| ASan + UBSan: full suite | 60 | 7.6 | 12.5 | 12.6 |
| macOS Clang (Intel): test | 49 | 6.5 | 12.5 | 15.9 |
| Experimental API: test | 63 | 6.1 | 7.1 | 8.0 |

## Why the runs of #739 and #740 were cancelled

Facts:

- 12 pull-request revisions produced 132 pull-request runs (plus 12 licensing
  runs on push). All 384 runnable jobs ended cancelled **without ever getting a
  runner**; no code of those revisions was built or tested.
- 10 of the 12 revisions were still live when the next one was pushed. Most
  workflows have no `concurrency` block, so nothing superseded them.
- Their runs ended in one burst: 249 runs on 34 SHAs, all of campaign #555
  branches, concluded between 07:40:44 and 07:46:08 UTC on 23 December, with 580
  cancelled jobs, none with a runner. Their median age was 155 minutes.
- All 42 sampled annotations from the burst say the run was cancelled on request of a
  user (or a token acting for one), not by a concurrency group.

Inference: 249 cancellations in under six minutes points to a script or an API
loop, as the web interface cancels one run at a time. **Who or what issued it is
unknown** from the API data.

Why they were still queued: the backlog was hours long. In a separate look at
229 successful or failed runs created between 19:00 and 22:00 UTC on 22
December, the 339 jobs that ran waited a median 8.1 hours (maximum 10.5) and
started from about 01:00 on 23 December. Across the whole sample no more than 18
jobs, of which 5 macOS, were seen running at once. That matches the concurrency
limits GitHub documents for a free account (20 jobs, 5 macOS), which were not
checked against this account; the sample is partial, so it does not prove what
held every slot.

## Runner acquisition failures

Distinct from the burst above: a hosted runner is sometimes never assigned and
GitHub cancels the job with "The job was not acquired by Runner of type hosted
even after multiple attempts"; the run then concludes `failure`. On pull request
#743 at head `07fa8b68` (24 December), seven `macos-15-intel` jobs ended that way
after 20 to 35 minutes of waiting; the eighth, the GUI job, got a runner and
passed. None of the seven is a required check.

## Historical audit claims

| Claim | Verdict | Evidence |
|---|---|---|
| 23 workflow files | Confirmed | 23 files |
| 11 workflows on a typical PR | Confirmed for a stacked PR | 12 into `master`; median 12, range 11-15 in the sample |
| 32-34 runnable jobs | Confirmed, upper bound low | median 32, range 32-35 |
| 8 macOS Intel jobs | Confirmed | median 8 |
| ~154 runner-minutes per successful PR | Roughly confirmed | 145.9 (n=19), range 132-159 |
| ~58 min total (3 runs) | Refuted as typical | 70 min best case, 127.5 across n=43, p95 846 |
| ~17 min to the required checks | Refuted as typical | 13.8 best case, 29.1 across n=43, p95 343 |
| Superseded runs almost never cancelled | Confirmed | of the 11 workflows of a stacked PR only `release-check.yml` has `concurrency` (6 of 23 files have it); see #739/#740 |
| No ccache | Confirmed | no workflow mentions it |
| CTest essentially sequential | Confirmed | only the arm64 native job passes `--parallel`; no test preset used by `cmake.yml` sets `jobs` |
| Redundant compilations | Confirmed | ~30 compiling jobs per set, no shared cache or artefact |
| macOS SDL2 install 22-34 min | Confirmed, tail is worse | median 27.1, p95 46.3 (n=51) |
| Research Python tests in CI to be checked | Not settled here | some `test_*.py` files are named by no workflow or CMake file; needs a dedicated inventory |
| #739/#740: 132 workflows on 12 revisions, all cancelled | Confirmed | exactly 132 pull-request runs |
| Latest revisions: 32 jobs cancelled without runner each | Confirmed | 32 + 2 skipped on both heads |

## Limits

- One nine-day window dominated by an intensive multi-agent campaign. Queue
  figures depend on that load and will not repeat under normal use.
- Successful job medians mix pull requests (without `slow` tests) and pushes.
- No cache hit rate exists yet, as there is no compiler cache.
- Test counts and coverage are not derived from this telemetry.
