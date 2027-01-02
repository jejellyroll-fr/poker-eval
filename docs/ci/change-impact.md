# Change-impact plan (shadow mode)

`scripts/ci/change_impact.py` reads the diff of a pull request and prints which
jobs the change can affect, and why. **Nothing reads the plan**: no job is
removed or made conditional. The `inventory` job of `licensing-inventory.yml`
writes it to its step summary.

## What the plan says

Impacted domains and inputs, required jobs with a reason each, skippable jobs,
complementary validations, uncertainties, and `full_validation` with its
reasons. The seven required checks are always selected. The script always exits
0.

Any doubt means full validation: CI infrastructure (`.github/`, `ci/`,
`scripts/ci/`), a path no rule covers, unknown change status, shallow history, a
missing or ambiguous merge base, an empty diff, a fork, a stacked pull request
without a proven parent, unreadable configuration, any error.

Documents, research, examples and baselines are not excluded by extension: the
planner looks for who reads them (CTest, workflows, scripts).

A check whose inputs changed outside its own workflow path filter is reported as
a complementary validation, not as kept: GitHub does not start it.

## Adding or renaming a pull request job

Catalogue it in `.github/ci/change-impact.yml`. The planner's tests, run by the
`inventory` job in normal, `-O` and `-OO` modes, fail until it is there. While
nothing reads the plan, that shows as a failed step and the job stays green, so
open the step when you change the planner or a workflow.

```sh
python3 -m unittest scripts/ci/tests/test_change_impact.py
python3 scripts/ci/change_impact.py --base origin/master --head HEAD
```

The shadow workflow checks out the planner, rules and workflow definitions from
the pull request's base SHA into a temporary worktree. The planner reads the
base and head Git objects to classify the proposed changes. A change to CI
infrastructure still requests full validation. Local commands use the current
checkout unless you run them from a separate base worktree.

## Before the plan may skip anything

1. Run the planner and its rules from the base commit. The shadow workflow now
   does this. Any future gating must also protect the bootstrap from changes
   in the pull request and fail closed if the base policy cannot be loaded.
2. Leave required jobs unconditioned; condition only non-required jobs, at step
   level or through a gate job that always reports.
3. Collect plans on real pull requests and explain every failure of a job the
   plan would have skipped.
4. Treat a retargeted pull request as full, or subscribe to `edited`.
5. Decide the arm64 label and the weekly jobs separately.
6. Make the planner's test step blocking.
7. Do not list a path-filtered job as required in a full plan when GitHub would
   not start it.

The reference search is textual: a test that lists a directory, or builds a path
from pieces, is not seen. A replay over past pull requests found no planner
error, which is not evidence of safety.
