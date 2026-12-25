# CI optimisation results

State on 25 December 2026, after #743, #752, #753, #755, #762, #763, #766, #767,
#777 and #780. The measured pull-request set predates #780, whose planner step
adds about 2 minutes to `inventory` (21 s there, 157 s on `ef41e2d8`). The "before" figures are the
[baseline](performance-baseline.md) (15-23 December, `master` at `95ab199a`).

**The targets set for this work were 60-75 % less runner time per pull request
and 10-14 jobs. Neither is reached.** One complete pull-request set measured
afterwards used 25 % fewer runner-minutes, and a typical pull request into
`master` still runs 30 jobs. The macOS Intel tests and `cppcheck` stay on pull
requests by decision, and job selection by change runs in shadow mode only.

## Before and after

"After" runner figures come from **one** set (every pull-request run of head
`edfe344c`, all jobs executed). That set also triggered two path-filtered
workflows, and the test suites have grown since the baseline. It changed no C
source, which favours the compiler cache. Read the figures as one measurement,
not as a median.

**The gain is in install and test time.** Compile steps fell, but setup and
"mixed" steps rose (4.3 to 6.6 and 8.6 to 10.9 minutes): build, setup and mixed
together went from 50.7 to 50.8 minutes.

| Indicator | Before | After | Change | Proof |
|---|---|---|---|---|
| Workflows per pull request into `master` | 12 | 11 | -1 | #763 merged `examples-build.yml` into the install test |
| Runnable jobs per pull request | 32 | 30 | -2 | job list of head `ef41e2d8` |
| Linux x64 jobs | 20 | 19 | -1 | same |
| macOS Intel jobs | 8 | 7 | -1 | same |
| Windows / Linux arm64 jobs | 3 / 1 | 3 / 1 | 0 | same |
| Runner-minutes per set | 145.9 (median, n=19) | 109 (n=1) | -25 % | `analyze_actions.py` on `edfe344c` |
| of which macOS Intel | 62.3 | 38.9 | -38 % | same; mostly the SDL2 install |
| of which Linux x64 | 56.4 | 48.1 | -15 % | same |
| of which Windows | 19.1 | 18.6 | none shown | same |
| of which Linux arm64 | 8.2 | 3.8 | -54 % | same; parallel CTest |
| Queue of the last required check | 14.3 min median | not comparable | - | depends on the load of the shared runner pool |
| Compile steps per set | 37.8 min (mean) | 33.3 min (n=1) | -12 % | step categories; Windows and macOS have no cache |
| Test steps per set | 53.6 min (mean) | 46.0 min (n=1) | -14 % | same, with more tests |
| Install steps per set | 31.9 min (mean) | 3.0 min (n=1) | -91 % | same; pinned SDL2 (#753) |
| Time to the seven required checks | 13.8 min best case, 22.6 median | 12.5 min (n=1) | not established | under campaign load other sets took up to 48 min |
| Compiler cache hit rate | no cache | 98-99 % on Clang, Release, ASan, Valgrind; 62-71 % on the other cached jobs | new | job logs of `edfe344c`, a change to `tests/CMakeLists.txt` |

### CTest steps

Parallel CTest (#766) has one to three runs per job; the tables are in that pull
request.

- Faster: Linux GCC and Clang, Windows MinGW, Linux arm64, Release Build & Tests,
  Native Tests (macos-15-intel).
- No gain established: Windows MSVC, Experimental API, macOS Clang (Intel).

Native Tests (macos-15-intel) took 800-1392 s one test at a time (six
pull-request runs, median 956 s) and 410-671 s in parallel (three runs, median
552 s).

Single runs are noisy: between two consecutive `master` pushes (`ce68fbc0`,
`88cfd3be`) the ASan suite, which still runs one test at a time, went from 856 s
to 513 s. Do not read a gain from one pair of runs.

On `push`, Native Tests (ubuntu-24.04-arm) cannot go much under 10 minutes: the
`slow` test `pe_preflop_tree_flop_resolves_with_mpf` alone takes 611 s.

### macOS Intel GUI job

`brew install sdl2` took a median 27.5 minutes (p95 39.8). The pinned framework
install of #753 takes seconds. The whole `gui-build` job took 167, 183, 190, 226
and 324 s in five successful runs; the slowest spent its time compiling, so one
run in five missed the target of under 5 minutes set in #744.

## Coverage

No test or program was removed from pull requests. The two `examples-build` jobs
are gone: the examples are now built and run inside the install tests.

Tests executed by the `push` runs on `master`, per job:

| Job | `95ab199a` (before) | `88cfd3be` (after) |
|---|---|---|
| Linux GCC | 532 | 541 |
| Linux Clang | 532 | 541 |
| Windows MSVC | 529 | 538 |
| Windows MinGW | 518 | 521 |
| Native Tests (ubuntu-24.04-arm) | 503 | 506 |
| Release Build & Tests | 512 | 515 |
| ASan + UBSan (full suite) | 484 | 487 |
| Experimental API Build & Tests | 504 | 507 |

Main suite of each job; the small filtered steps are the same on both sides. The
increase includes tests added by other work in the same period. Do not add the
rows: the suites overlap. The macOS Intel jobs had no completed run to compare.

Python tests: at the start, five test files and twelve legacy Cython files on
`master` were run by no job. Every Python test file now either
runs or is listed with a reason in `.github/ci/python-tests.json` (#755): 98
files, of which 45 run by themselves, 33 through CTest, 5 in another workflow,
13 are excluded with a reason and 2 are quarantined as broken
(`test_multiway_equity.py`, `test_range_equity.py`). Ten of the 18 cases of
`test_setup_sdl2_macos.py` need macOS tools and run in no job yet.

Gates that could not fail were repaired: ISA flag leaks, Valgrind and release
packaging (#752), and Python tests now also run under `-O` and `-OO` (#755). The
Valgrind gate was exercised with a stub only (#748), the packaging check with a
fake tree and no release run (#747), and failed copies can still pass (#754).

## Projected, not measured

The change-impact planner (#780) only reports. A replay of 69 complete
pull-request sets from the baseline window puts 10 % of their runner-minutes
outside its plan, once the SDL2 and examples savings above are taken out. That
sample is not random, its data is not committed, and it was replayed before the
planner's later fixes. The conditions for activating it are in
#761.

## Still to certify

| Item | State |
|---|---|
| SDL2 steps of the macOS arm64 release job (#753) | never run: the hosted arm64 pool has not served a `master` run since the merge |
| Runner-minutes of a `push` to `master` (215.8 before) | no complete set measured since |
| "No new timeout or flake over 3 parallel runs per job" (#759) | fewer than three runs read per job |
| Compiler cache under normal use (#758) | hit rates from a few runs; repository cache usage was 10.2-10.4 GB on 25 December, mostly entries saved by pull requests before #767 |
| Windows, macOS and FreeBSD compile time | no compiler cache there |
| Median runner-minutes after | needs a sample comparable to the baseline, from a period with normal load |
