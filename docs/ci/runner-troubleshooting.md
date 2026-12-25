# Runner troubleshooting

Decide first whether the code failed. The mechanisms behind the macOS cases are
described in [docs/ci.md](../ci.md); this page is the lookup table.

## Did the job run at all?

```sh
gh run view <run-id> --json jobs --jq '.jobs[]
  | select(.conclusion != "success" and .conclusion != "skipped")
  | "\(.databaseId)\t\(.conclusion)\tsteps=\(.steps | length)\t\(.name)"'
```

| Observation | Meaning | Action |
|---|---|---|
| `cancelled`, `steps=0`, annotation "not acquired by Runner of type hosted" | no runner was assigned | re-run the job (below); do not look for a regression |
| `cancelled`, `steps=0`, a newer push exists | superseded run | read the newer run |
| `cancelled` with steps | superseded, cancelled by hand, or the job hit `timeout-minutes` | read the annotation |
| `failure`, `steps=0` | the job could not start: unknown label, rejected action | fix the workflow; a re-run changes nothing |
| `failure` with a failed step | a real step failed | read that step's log |

Re-run one job rather than the run, with the id of the current attempt:

```sh
gh api -X POST "repos/{owner}/{repo}/actions/jobs/<job-id>/rerun"
```

`{owner}` and `{repo}` are filled in by `gh` from the current repository. A
re-run keeps the original commit and workflow file, so it cannot pick up a fix
pushed since.

A required check with no result is not a success. Do not merge past it.

## Symptoms

| Symptom | Cause | Action |
|---|---|---|
| macOS arm64 jobs cancelled after 15 to 20 minutes | hosted arm64 pool is out | `macos-arm64-capacity-rerun.yml` retries once; then retry later, or remove the `macos-arm64` label |
| The `macos-arm64` label starts nothing | the pull request targets a branch other than `master` or `development` | dispatch `macos-arm64.yml` on the branch |
| Adding any label restarts the arm64 legs | the workflow listens to `labeled` and `unlabeled` | expected |
| macOS Intel jobs cancelled with no step | Intel pool starved; not required checks | re-run the job when the result is wanted |
| `Native Tests (arm64)` times out on several unrelated cases at once | the runner stalled | see `macos-arm64-stall-check.yml` and the sampler lines in the step log |
| A test times out only on macOS Intel (seen in December 2026: `test_wop_vad_heldout_games`, `test_wop_vad_exhaustive_games`, `test_mpf_hilo8`) | the image is slow, `ctest --parallel` makes a long case share its CPU, and the test is close to its own `TIMEOUT` | compare its duration on the other legs before raising the budget |
| `Temporary failure resolving 'azure.archive.ubuntu.com'` | apt mirror | the sanitizer and GPU jobs retry and switch resolver; re-run if all attempts failed |
| `403` from an unrelated apt feed during `apt-get update` | a preinstalled third-party source | restrict the update to the Ubuntu source, as `cmake.yml` does |
| `Failed to download Unity framework` at configure | network; checkouts do not fetch submodules | re-run |
| macOS Intel GUI job fails while installing SDL2 | download failure or SHA-256 mismatch of the pinned disk image | re-run; to upgrade, change `version` and `sha256` together |
| `test_deterministic_benchmarks` fails with `Expected … to be less than 2.5` | timing variance on a shared runner | re-run; if it recurs on the same change, treat it as a real failure |
| `ci.yml` performance warning against the baseline | hosted hardware differs from the baseline host | informative |
| Omaha gate fails on time only, fingerprint and counters green | runner family changed or host noise | follow the recalibration steps in docs/ci.md |
| Required check stays "Expected", run never appears | pull request has merge conflicts, or the workflow is disabled | resolve the conflict or check the Actions tab |
| Stacked pull request closed after its parent merged | base branch deleted | see *Stacked pull requests* in docs/ci.md |

## A queue that does not move

```sh
gh run list --status queued --limit 50
gh run list --status in_progress --limit 50
```

Hosted concurrency is limited per account, and macOS has a lower limit of its
own. Superseded pull request runs cancel themselves (see *Superseded runs* in
docs/ci.md); re-runs do not, so cancel a stale re-run by hand with
`gh run cancel <run-id>`. Never cancel another branch's runs to get ahead.

## The cache

```sh
gh api "repos/{owner}/{repo}/actions/cache/usage"
gh cache list --sort size_in_bytes --limit 20
```

A compiler cache that restores nothing is only a slower build: the first run
after a compiler or image update is cold until `master` saves again.

GitHub evicts the least recently used entries past the repository quota. An entry
created by a pull request run is visible to that pull request only.
