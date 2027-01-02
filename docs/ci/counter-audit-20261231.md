# CI counter-audit, 31 December 2026

## Decision

The recent sample does not establish the epic's 60–75% runner-time reduction or its 10–14 job target. Keep the existing required checks and coverage. A fresh, sufficiently large set of completed runs on the current workflow revision is needed before certifying the targets.

## Measurements

The historical baseline at `95ab199a` reports 145.9 runner-minutes per successful PR set (n=19), 32 median runnable jobs, and 22.6 minutes to the required checks for green candidates (n=35). See [the baseline](performance-baseline.md) and [the earlier audit](optimization-results.md) for selection and coverage details.

The 27–29 December collection contains 96 runs grouped into nine sets. Only one PR set was fully successful. It used 119.2 runner-minutes, 32 runnable jobs and 49.1 minutes to the seven required checks. The last required check, Linux GCC, spent 37.2 minutes queued and 11.9 minutes executing. Its head was `73c2f2dde0682a319b94de2a4a2354276a1a87be`. The observed runner time is about 18% below the historical median, with a single observation and different change scope. This is not a measured median improvement.

Three PR sets failed. Three push sets were cancelled and two reached the required checks with other checks incomplete or unsuccessful. Their runner times cannot be compared to complete successful sets. A second collection covering 29–31 December contained 85 runs in eight sets, with three failed PR sets, one cancelled push set and four in-progress push sets. It added no fully successful PR set. Queue times reflect shared runner load and should be reported separately from execution time.

These windows precede the latest workflow changes. The weekly sanitizer introduced by #774 still needs a scheduled run on the new revision. The failure-report unit tests exercise forced failures locally. The macOS runner migration in #745 also needs fresh completed-run measurements. Historical coverage counts in the earlier audit remain evidence for that revision only. No tests or required checks are removed by this audit.

## Reproduction

From the repository root, with authenticated `gh` access:

```sh
python3 scripts/ci/analyze_actions.py fetch --repo jejellyroll-fr/poker-eval --out /tmp/poker-741-completed --since 2026-12-27 --until 2026-12-29 --green 8 --push 5 --max-calls 1000
python3 scripts/ci/analyze_actions.py analyze --data /tmp/poker-741-completed --json /tmp/poker-741-completed.json --markdown /tmp/poker-741-completed.md
python3 scripts/ci/analyze_actions.py fetch --repo jejellyroll-fr/poker-eval --out /tmp/poker-741-telemetry --since 2026-12-29 --until 2026-12-31 --green 5 --push 5 --max-calls 1000
python3 scripts/ci/analyze_actions.py analyze --data /tmp/poker-741-telemetry --json /tmp/poker-741-report.json --markdown /tmp/poker-741-report.md
```

The accompanying [aggregate snapshot](counter-audit-20261231.json) preserves the selected sets and metrics. GitHub run conclusions and retained history can change, so a later fetch may differ. The first collection's `runs.jsonl` SHA-256 was `b77d8cd6f2c23075f0277ceb5b3e9585a82ad35e2c7e50d2ae458eaa95d5806f`; its `selection.json` SHA-256 was `9c456497fb88024e98ed01643ed2d06889e06c490db71a1b57578bc9c3cb6274`.

Repeat the audit after the migrated workflows have completed. Compare successful PR and push sets separately, record workflow revisions and change scope, and compare test counts by platform before changing branch protection.

## Queue observation, 2 January 2027

The [read-only snapshot](queue-snapshot-20270102.json) recorded 829 queued
workflow runs and one in progress at collection time. All 23 jobs in the four
selected release-candidate runs were queued, with no assigned runner or steps.
The API supplied `started_at` values for these jobs. Those values alone do not
prove execution. The snapshot does not identify why runners were unavailable.
It also cannot establish a change in runner-minutes or certify the release.

Reproduce the collection with an authenticated `gh` installation and a new path

```sh
python3 scripts/ci/inspect_actions_queue.py --repo jejellyroll-fr/poker-eval \
  --limit 100 --run 53231539328 --run 53231542273 --run 53231545201 \
  --run 53231547831 --output /tmp/actions-queue-snapshot.json
python3 -m unittest scripts/ci/tests/test_inspect_actions_queue.py
```

The workflow breakdown covers the latest bounded sample. Run age measures
time since creation, and the counts can change while the API is queried.

## Comparison cohort

The analyzer also reports `pull_request/observed_complete_first_attempt`.
It requires the seven successful checks, successful completed runs, and
successful jobs with runner and execution timing evidence. Skipped jobs do not
cost execution time. Reruns, cancellations, pending jobs and missing or reversed
timestamps exclude the set. Each set lists its `comparison_exclusions` in the
JSON report. The broader groups remain available for operational diagnosis.

This cohort only validates the workflows actually collected. Before claiming a
gain, verify the expected workflow inventory for each change and record the
workflow revision and scope. A workflow not yet created by GitHub is invisible
to the analyzer. The current queue snapshot does not establish a gain.

## Revision-bound workflow inventory

`analyze --workflow-inventory PATH` adds an inventory-matched cohort. Supply
an independently reviewed JSON inventory for the exact event, head SHA,
branch and PR number. Push and schedule entries omit the PR number. The
`rules_revision` identifies the trusted revision used to determine expected
workflows, including event and path filters. Example with illustrative hashes

```json
{
  "schema": "actions-workflow-inventory/v1",
  "sets": [{
    "head_sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "event": "pull_request",
    "head_branch": "topic/example",
    "pull_request_number": 123,
    "rules_revision": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "workflows": ["ci.yml", "cmake.yml", "infra-sanitizers.yml"]
  }]
}
```

The analyzer rejects duplicate inventory entries and excludes missing,
unexpected or duplicate workflow runs from this cohort. Sets without an
inventory remain unverified. Inventory entries with no observed set are listed
separately. The existing successful first-attempt checks still apply. The
inventory is an external assertion of expected workflows. Review its rules and
change scope independently before using the cohort for a gain claim.

```sh
python3 scripts/ci/analyze_actions.py analyze --data /tmp/poker-741-telemetry \
  --workflow-inventory /path/to/reviewed-inventory.json --json /tmp/ci-matched.json
```

## Ambiguous required check names

The analyzer excludes sets where multiple jobs share a required check name.
A successful job with the same name cannot establish which check satisfied
branch protection. The report lists the ambiguous names and excludes the set
from first-attempt comparison cohorts.
