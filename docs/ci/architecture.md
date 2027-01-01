# Validation tiers

This page says which validation belongs where and what a change to that split
has to prove. Per-workflow behaviour is in [docs/ci.md](../ci.md), the list of
guarantees and the jobs that hold them in
[validation-matrix.md](validation-matrix.md), local commands in
[local-validation.md](local-validation.md), and failures that are not code
failures in [runner-troubleshooting.md](runner-troubleshooting.md).

It takes the jobs of commit `95ab199a`, with superseded runs cancelled, the
examples run inside the install tests and SDL2 installed from a pinned framework
on macOS. **In effect** means what the workflows do; **proposed** means nothing
has changed yet. Measured figures are in
[performance-baseline.md](performance-baseline.md).

## Four tiers

| Tier | When | Purpose | Contents in effect | Proposed changes |
|---|---|---|---|---|
| 0, local | before a push | catch what costs seconds to find | nothing is enforced | the commands in [local-validation.md](local-validation.md): targeted tests, lint, registration checks |
| 1, pull request | `pull_request` | decide whether the change can merge | every build workflow, 30 runnable jobs on a typical C change (32 at the baseline, before the examples merge) | required checks unchanged; the other jobs selected by what the change touches |
| 2, after merge | `push` to `master` | extended and complementary configurations | the same jobs as tier 1 except the `release-check.yml` wheels and FreeBSD, the Omaha gate and the solver benchmark smoke; plus the macOS arm64 legs (with their wheel) and the `slow` tests | receives what leaves tier 1 |
| 3, scheduled and release | weekly, nightly, tags, manual | exhaustive certification | weekly `ci.yml` (Monday, adds Debug + Sanitizers and benchmarks), weekly wheels, nightly macOS arm64, `release.yml` | weekly run of the `sanitizer-skip` tests, FreeBSD in the weekly release check |

`ci.yml` is scheduled **weekly**. The only nightly run is `macos-arm64.yml`.

## Four kinds of check

GitHub enforces only the first kind. The repository has no written policy for the
others, so the second row is a proposal.

| Kind | Members | A red result means |
|---|---|---|
| Required by branch protection | `Linux GCC`, `Linux Clang`, `Windows MSVC`, `Windows MinGW`, `Native Tests (ubuntu-24.04-arm)`, `Release Build & Tests`, `ASan + UBSan (full suite)` | the merge button stays blocked (administrators are not bound: `enforce_admins` is off) |
| Blocking by project policy (proposed) | every other job that can fail: portable, cross-module, experimental, backend parity, Valgrind, GPU and CUDA compile, GUI, install tests with the examples, wheels, FreeBSD, licensing, the macOS Intel legs and the path-filtered research and solver workflows | explain it on the pull request before merging; a job that never got a runner is re-run, not explained |
| Informative | `cppcheck` (`continue-on-error` and `\|\| true`), the compute benchmark guard (`--warn-only`), performance reports, the label-only arm64 legs | nothing gates on it |
| Release certification | `release.yml`, the replay in `release-check.yml`, SBOM and notice verification, installed-wheel tests | do not publish |

Valgrind calls itself "Gating" in `infra-sanitizers.yml`. It fails its job, but it
is not a required check.

## Rules for any change to the split

1. A workflow that produces a required check gets no `paths` filter (the check
   would stay pending) and its required jobs get no job-level `if:` (a skipped
   job counts as success).
2. Required jobs cannot move into a reusable workflow: the check would be renamed
   to `caller / job`.
3. A job that leaves tier 1 must run on every `push` to `master`, and `master`
   runs must not be cancelled (see *Superseded runs* in docs/ci.md; the
   exception kept there is `macos-arm64.yml`, where a newer push supersedes the
   older run, so it cannot compensate for every commit). The Omaha
   gate, the solver benchmark smoke and `release-check.yml` have no `push`
   trigger today, so they need one first.
4. Somebody has to read `master`. A tier 2 failure blocks nothing by itself:

   ```sh
   gh run list --branch master --event push --status failure --limit 20
   ```

5. No `branches:` filter under `pull_request`: stacked pull requests target
   feature branches. `macos-arm64.yml` still has one (`master`, `development`),
   so the `macos-arm64` label does nothing on a stacked pull request.
6. Retargeting a pull request does not start a new run; the next push does.
7. `Portable Build & SIMD Dispatch`, `Experimental API Build & Tests` and the
   macOS Intel CMake leg hold coverage that no required check holds. Read
   [validation-matrix.md](validation-matrix.md) before filtering any of them.

## Proposed frequency changes

Minutes are per-job medians of successful pull request jobs from the
[baseline](performance-baseline.md) (15 to 22 December 2026, one load-heavy
window). "Unique" counts heads, among 300 failed pull request runs from 3 to 22
December, where the job failed on an executed step and no required job failed in
those runs. Cancelled runs and earlier attempts are invisible to that count, so
zero is weak evidence.

**Decision (24 December 2026): the macOS Intel tests and `cppcheck` stay on pull
requests.** No coverage was removed from pull requests, and none of the rows
below has been applied. They are kept as a record of the options and their cost.

**Safe now** means the signal is kept elsewhere or caught no defect in that
window. It does not mean the selection mechanism exists: selecting one leg of a
matrix needs a split job, a computed matrix or change-impact detection.

| Job | Proposed pull request rule | Class | Evidence | Compensation | Risk | Jobs, minutes saved |
|---|---|---|---|---|---|---|
| `cppcheck` | not on pull requests | safe now | cannot turn a run red | every `master` push | a finding is seen after merge | 1, 1.9 |
| `Native Tests (macos-15-intel)` | not on pull requests | safe now, two conditions | 16 unique heads: 15 test timeouts, 1 timing-variance assertion; no platform defect identified | every test it passed at the baseline also passed on arm64 Linux (required) and in the macOS Intel CMake leg; Debug x86_64 under ASan (required) | a macOS-only Debug assertion lands on `master`; those timeouts turn `master` red unless fixed first | 1, 15.6 |
| GUI, macOS Intel and Windows legs | when `tools/**`, `include/**`, CMake files, the workflow or the SDL2 action change | safe now | 1 unique head, an SDL2 download failure | Linux GUI leg on every pull request, all legs on `master` | a compiler-specific GUI break from a `src/**` change lands on `master` | 2, about 4 once SDL2 is no longer built from source (30.9 at the baseline) |
| GPU (both) and CUDA compile | when `src/gpu/**`, `include/**`, `src/solver/adapters/compute_*`, GPU examples, CMake files or the workflows change | safe now | unique: CUDA 1 (build), GPU Linux 0, GPU macOS 1 (checkout failure) | every `master` push | a `src/core/**` change that breaks device code lands on `master`; add `src/core/**` to the filter if in doubt | 3, 5.5 |
| Install tests, macOS Intel legs | when `include/**`, CMake files, `ci/install_check/**` or the examples change | safe now | 1 unique head, a checkout failure | Linux shared, static and OpenMP on every pull request | a dylib install or rpath break from `src/**` lands on `master` | 2, 4.0 or more (examples time not included) |
| `macOS Clang (Intel)` (CMake) | only on macOS-sensitive paths | needs evidence | 2 unique heads (dependency download, timing-variance assertion) | `master` push | it is the only pull request run of `pe_metal_cfr_parity` and `test_compute_regret_gpu`, and the only macOS test signal left once the native leg moves | 1, 8.7 |
| `Wheel (macos-15-intel)` | only on packaging paths | needs evidence | 0 unique, but the replay exists because release v1.3.0 shipped without its Linux and macOS wheels | weekly run; add a `master` push trigger first | broken release wheels | 1, 2.9 |
| Non-required native jobs on research or documentation-only changes | skipped | needs evidence | the change cannot reach native code if the path map is right | `master` push | a wrong path map skips silently; run it in shadow mode first | up to 22 |

Kept on every pull request, with the reason:

| Job | Why |
|---|---|
| `Experimental API Build & Tests` (7.8 min) | only pull request run of `test_modern_equity`, and of four `slow` tests |
| `Valgrind` (2.6 min) | builds every target including examples, which the portable job can then rely on; 2 of its 3 unique heads were build failures |
| `Build (FreeBSD x86_64)` (2.4 min) | 2 unique heads, both in the FreeBSD build |
| portable, cross-module, backend parity, Linux install tests, licensing | each holds a configuration or check of its own for about 2 minutes or less |

### Projected effect

Projections from those medians for a change to core C that touches no header,
CMake file, GUI or GPU source. Nothing here was measured on a changed workflow.
The sum of medians at the baseline is about 151 runner-minutes (the baseline
median per pull request is 145.9). "In effect" removes the SDL2 source build
(about 2 minutes assumed for that job) and the separate examples jobs; it leaves
out the time of the example steps inside the install tests and of the new SDL2
download and launch smoke.

| Scenario | Jobs | Runner-minutes | Saved against the baseline | Saved by tiering alone |
|---|---|---|---|---|
| baseline `95ab199a` | 32 | 151 | | |
| in effect | 30 | 122 | 20 % | |
| safe-now rows | 21 | 91 | 40 % | 25 % |
| plus needs-evidence rows except the research one | 19 | 79 | 48 % | 35 % |
| research or documentation-only change, with change-impact | 8 | 54 | 64 % | 56 % |
| floor: the required checks alone | 7 | 54 | 65 % | 56 % |

- The seven required checks are about 54 of those minutes. Tiering cannot reach a
  60 to 75 % reduction on a C change; shorter required jobs have to supply the
  rest. Parallel `ctest` and a compiler cache are now in effect (see
  docs/ci.md) and are not part of the projection above; one complete set
  measured since is in [optimization-results.md](optimization-results.md).
- 10 to 14 jobs is not reachable for a C change by frequency alone. Merging the
  three Linux install jobs would lower the job count without lowering coverage.
- Under load it is queueing, not execution, that sets the feedback time, so the
  job count matters beyond the minutes.

For #745, the Intel legs move to `macos-26-intel` and retain the
`macos-x86_64` release asset. The native release build targets macOS 15.
This preserves Intel coverage while the hosted image is available. The
[macOS 15 retirement announcement](https://github.com/actions/runner-images/issues/15456)
sets deprecation for 2027-08-02 and retirement for 2027-11-29. The
[runner reference](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)
lists `macos-26-intel` as a supported label. Historical timing records retain
the image names used for those runs. Hosted Intel builds and wheel compatibility
still need verification on the new image.

## Full validation on demand

The mechanism proposed is `workflow_dispatch` on the pull request branch, run by
someone with write access. A dispatched run is not a `pull_request` event, so it
ignores path filters, runs the `slow` tests and runs every leg.

In effect today:

```sh
BRANCH=<pull request head branch>
for wf in ci.yml infra-sanitizers.yml release-check.yml macos-arm64.yml \
          omaha-turn-regression.yml solver-benchmark-smoke.yml \
          sequence-form.yml solver-oracle-mutations.yml; do
  gh workflow run "$wf" --ref "$BRANCH"
done
```

`cmake.yml`, the two install tests, the two GPU builds and `gui-build.yml` have
no `workflow_dispatch` trigger yet, so they cannot be dispatched. They already
run on every pull request.

Limits:

- It tests the branch head, not the merge with the base that `pull_request` tests.
- It creates checks with the same names on the head commit. Never use it to
  replace a red pull request result.
- A fork branch cannot be dispatched. Do not copy unreviewed fork code into the
  repository to do it: the run gets the repository token.
- The branch must contain the version of the workflow that has the trigger.

Two other mechanisms were rejected. A `full-ci` label needs `labeled` in the
trigger types, which re-runs the required workflows on every label change. A
dispatcher calling reusable workflows renames checks, and every called workflow
would evaluate `github.workflow` to the caller's name, so their concurrency
groups would cancel each other.

## Reusable workflows and composite actions

Extract only where it removes a real duplicate.

| Candidate | Form | Benefit |
|---|---|---|
| apt install with retries and DNS fallback, copied three times (`infra-sanitizers.yml` twice, `gpu-build.yml`) | composite action | one place to fix mirror failures; check names unchanged |
| pinned dependency installs and compiler cache setup | composite action | shared by several jobs; check names unchanged |
| release build steps, mirrored by hand between `release.yml` and `release-check.yml` | reusable workflow | removes a "keep the two in step" comment; neither file produces a required check. Its concurrency group must use a literal prefix |

## Aggregated required gate (future, not applied)

One required check, `ci-required`, would let jobs move and rename without editing
branch protection. The obstacle is that the seven checks live in three workflow
files and `needs` does not cross files.

1. Move the seven jobs into one workflow, keeping their names.
2. Add the gate, which must run even when a dependency fails, and must require
   success rather than the absence of failure:

   ```yaml
   ci-required:
     if: always()
     needs: [cmake, native-arm64, release, asan]
     runs-on: ubuntu-latest
     steps:
       - env:
           RESULTS: ${{ join(needs.*.result, ' ') }}
         run: |
           for r in $RESULTS; do test "$r" = success || exit 1; done
   ```

3. Run it beside the seven required checks for several weeks.
4. Only then does the owner change branch protection, in one step.

A gate that reads other workflows through the checks API was rejected: it needs
extra token permissions and races with runs that have not started.

## Self-hosted runners

None is registered. The repository is public and belongs to a user account, and
only first-time contributors need approval before their pull request runs. A
`pull_request` run from a fork uses the fork's copy of the workflow, so a
`runs-on` value or an `if:` guard in YAML is not a security boundary. Do not
register a self-hosted runner on this repository for pull request work. Options
that keep fork code away from owned machines are a private repository or a GitLab
mirror that builds trusted refs only, on ephemeral runners.
