# Aggregated required gate study

## Recommendation

Keep the seven existing required checks and branch protection unchanged. The shadow observer records a verdict after each completed source workflow on a pull request. Run it for several weeks after merging, compare its verdicts with the seven checks, then review the results with the repository owner. A future single-workflow gate using `if: always()` and `needs` requires moving the source jobs into one workflow or exposing them through reusable workflows. GitHub does not allow `needs` across separate workflows.

## Shadow behaviour

The observer reads Actions metadata for the exact PR and head SHA. It selects the latest run and its latest attempt for each of the three source workflows. All seven named jobs must appear exactly once and conclude `success`. A completed workflow with a missing, duplicate, failed, cancelled, skipped, neutral or otherwise non-successful required job produces a failure. Workflows still running or absent remain pending unless another completed workflow already proves failure. The summary records the distinction. The observer never modifies branch protection or posts a required check.

The `workflow_run` event runs code from the default branch with read-only permissions. It never checks out or executes PR code. A PR association may be absent, particularly for forks. Such events produce no verdict. A partial rerun can omit previously successful jobs and therefore fail conservatively. A source run that never starts leaves the result pending. These limitations must be measured before considering promotion. The observer's own green job status can accompany a pending summary, so its job must never be made required.

## Validation and rollout

Run `node --test scripts/ci/tests/aggregate_required_gate.test.cjs` for success, failure, cancellation, skip, missing and duplicate jobs, and PR/attempt isolation. After deployment, compare summaries against the actual required checks for ordinary, stacked, fork and rerun PRs. Record missing associations, pending results, API failures and mismatches. Do not infer success from a missing result. Review observed coverage and false negatives before proposing a consolidated workflow. Only the owner can approve a later branch-protection change.

Each required workflow completion can start a shadow evaluation. Evaluations
for the same event, pull request and commit supersede one another. Events
without an associated pull request retain their individual run IDs.
The newest evaluation reads the current required runs through the API. This
concurrency applies only to the read-only shadow workflow. Required jobs and
branch protection are unchanged. Measure runner use after deployment before
claiming a saving.
