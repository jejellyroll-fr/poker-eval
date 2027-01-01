# Studio board studies

During a run or resume, the display uses the current batch scheduler's job
events to distinguish queued, running and failed jobs. Attempt directories
from an earlier invocation do not imply that a job is currently running.

The Board Studies tab opens a local study window. The first release supports
synthetic, heads-up PLO4 river games with explicit weighted ranges, at most
512 combinations per seat. It uses the existing batch orchestrator and
protocol v1, the native Lane A memory preflight, and the independent PLO4
certifier. No campaign schedules or solver defaults are changed.

## Run a study

Build Studio and the two native tools in the same build directory.

```sh
cmake --build build --target poker-eval-studio pe-plo4-lane-a pe-plo4-certify
```

The window requires Python 3 with Tk. Studio uses
`/usr/bin/python3` on macOS, `python3` on Linux and `python` on Windows. Set
`PE_STUDIO_PYTHON` to an absolute interpreter path to override it. The
source checkout must remain available to the Studio build. On Windows, use
the directory containing the native `.exe` files. The worker is assigned to
a Windows job before it can launch descendants. Cancellation closes that
job, stopping only its processes. If job assignment is denied, the study
fails without starting the worker.

Copy `tools/examples/studio-board-plan.json` and replace the example
`source_commit` with the full revision used to build the binaries. Each
enabled board supplies its board, two weighted ranges, pot, stack, blind,
minimum raise, pot fractions, iteration cap, seed and target as a percentage
of the initial pot. Set `enabled` to false to exclude a board. The example
uses synthetic hands only. The source revision is declared by the operator.
The adapter also records binary hashes and rejects changed binaries.

Select the plan, binary directory, fresh output directory and memory budget.
Preview shows the included and excluded boards, ranges, quality targets and
memory estimates. The initial implementation runs one worker at a time.
The native solver checks the memory budget again before solving. Estimates
are planning estimates and do not bound total process RSS.

Run fresh creates a study marker, generated protocol inputs, attempts and
immutable per-job results. Cancel stops the worker and its descendants.
Resume requires the same plan, binaries and budget. Completed jobs are
reused once. An interrupted job restarts from its beginning; this release
does not resume inside a native solve checkpoint. A verified result that
misses its target is shown as censored. Status export creates a new file.
If Studio or the study window crashes, the study lock may remain. Inspect
the recorded PID and confirm the worker is gone before removing that lock.

## Validation

```sh
python3 -m unittest -v tests/test_studio_board_studies.py
PE_STUDIO_TEST_BIN="$PWD/build/tools" python3 -m unittest -v tests/test_studio_board_studies.py
```

The portable integration fixture exercises success, retry, interruption,
resume, the reference CLI and two independent output roots using synthetic
Python solvers. Window-close callbacks and worker failures are also tested.
The optional native integration test requires the two native binaries in the
specified directory and uses POSIX executable scripts. On Windows the suite
also checks job ownership and descendant cleanup. Run studies only with
synthetic offline inputs.
