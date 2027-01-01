# Proposed 1.3.7 candidate

This is preparation evidence for #796. It was written before publication.
The v1.3.7 tag (`48b15e38846be1f5ab41dcbe1b35f802c104b3eb`) and its GitHub
release were published on 2026-12-31 with the source archive only. The tag is
50 commits after the last candidate recorded here (`00f07d91`), and its
commit is not on `master`. v1.3.7 ranks the Badeucey Badugi half ace low
(#985); the fix ships from 1.3.8.
The tested source is `2532bc88db71008e22e86c8d0f586508661efbc4`.
The documentation and artifact-retention changes follow that source revision.

## Local macOS ARM64 evidence

The host ran macOS 27.0.1 and CPython 3.13.13 with ABI
`cpython-313-darwin`. CMake used AppleClang 21. The wheel was built with
scikit-build-core 1.2.1, then repaired with delocate 0.13.0 to bundle libomp.
The wheel is tagged `macosx_27_0_arm64` and does not establish support for
older macOS versions or other architectures.
This artifact is intended for the local macOS 27 ARM64 trial only. It cannot
be installed by pip on earlier macOS versions. Broader release support requires
a separately built and tested wheel with an agreed deployment target.

| Artifact | SHA-256 |
|---|---|
| `pypoker_eval-1.3.7-cp313-cp313-macosx_27_0_arm64.whl` | `f99b4f6a0b92a43ba4a26bbe209d940354439b368d1059030b39648e8a9ab5cf` |
| Installed `pypokereval.so` | `9d1e96ba931cd16d3faa38a792ba1d8aec0c2b91db76082696900c17c0ce9326` |
| `poker-eval-1.3.7-macos-arm64.tar.gz` | `e9b64bc9d1f010e3793a097d3e81049c9982fb84009d47003ab466beb4f9a322` |

The fresh environment loaded `/private/tmp/poker-796-fixed-venv/lib/python3.13/site-packages/pokereval.py`
and the adjacent `pypokereval.so`. Its project dependency on libomp resolves
inside the wheel. The native archive contained 1,012 members, including 258
under `bin/` and 84 under `lib/`. The extracted `pokenum` ran successfully.
License checks passed for the wheel and archive. An injected `cp` failure
made the packaging `find -exec ... {} +` fail, and the empty-directory check
detected an empty bin directory.

Build the candidate from the pinned revision in a clean checkout. Use
`uv build --wheel --python python3.13 --out-dir /tmp/wheels`, then
`delocate-wheel -w /tmp/repaired /tmp/wheels/*.whl`. Install the repaired wheel
in a fresh environment outside the checkout. The native archive used the
Unix packaging commands in `.github/workflows/release.yml` with a Release
build, examples and static and shared libraries enabled.

## Installed API results

The fresh wheel passed 7 multiway, 9 range, 4 2-7 routing, 12 independent
ranking and 6 Short Deck profile tests. The exact weighted three-player
regression exposed zero payouts before the histogram fix. Both the default
and classic enumeration paths now agree with independent results. The
generic Omaha high and Hi/Lo routes were checked at four, five and six hole
cards. The named `omaha5`, `omaha6`, `omaha85`, `omaha86`, `omaha5_8` and
`omaha6_8` Python routes remain unsupported. Consumers must withhold those
names until #797 certifies explicit dispatch. Generic calls do not enforce a
named pocket size.

Run `python ci/stabilization_candidate_probe.py` with the installed wheel's
interpreter. The independent enumeration uses 666 runouts per legal PLO4
assignment and 903 per NLHE assignment. The exact and sampled shares are
included in its JSON output. Three seeds used 40,000 samples each and a
predeclared absolute tolerance of 0.011452 for the 18 comparisons.

| Game | Exact shares by seat |
|---|---|
| PLO4 | `599/2664`, `319/592`, `1259/5328` |
| NLHE | `27/301`, `1095/1204`, `1/1204` |

## Trial and release gates

Pull request workflows retain tested wheels as Actions artifacts for seven
days. The native ARM64 workflow requires the existing `macos-arm64` label.
Use the artifact from the candidate revision for an isolated FPDB trial and
record the FPDB revision, platform, ABI and loaded module path. The local
wheel above has not been tested inside FPDB. Hosted CI and the FPDB trial
remain outstanding. Keep v1.3.6 pinned for rollback, and withhold unsupported
named variants. Check #747 and #607 evidence before a publication decision.

## Follow-up isolated FPDB trial

The [trial record](release-candidate-1.3.7-fpdb-trial.json) binds a repaired
macOS ARM64 CPython 3.13 wheel built from
`7b0ff0e1bfe077c44562428989df794904940f31` to the unmodified FPDB equity
module at `f994fa512a4af6fda0c33a08413096a0b6d0c197`. The trial replaces only
FPDB's logging import. It checks exact NLHE, PLO4 and 2-7 routing and three
seeded weighted PLO4 results against the independent reference. The installed
wheel passed 38 tests across multiway, range, 2-7 routing, ranking and Short
Deck profiles. The loaded extension is checked against the wheel bytes.

To reproduce, build and repair the wheel from the candidate revision as
described above, install it in a fresh environment outside the checkout, and
extract the pinned FPDB source file from its repository. Run with that
environment's interpreter.

```sh
git -C /path/to/fpdb-3 show \
  f994fa512a4af6fda0c33a08413096a0b6d0c197:fpdb_3_legacy/equity.py > /tmp/fpdb-equity.py
/path/to/venv/bin/python ci/fpdb_candidate_trial.py \
  --fpdb-equity /tmp/fpdb-equity.py --wheel /path/to/repaired.whl \
  --candidate-sha 7b0ff0e1bfe077c44562428989df794904940f31
```

This trial covers the equity adapter in isolation. It does not certify the
FPDB GUI, packaged application or other operating systems.

## Native archive follow-up

The Unix release packaging commands were run on macOS ARM64 from the same
source revision. The archive SHA-256 was
`cbd9b1a355894e933355788b5df5f126a690290091273b8fc267ffa086bd47b3`.
The 993 archived files passed the reference notice-byte check. The extracted
`pokenum` returned the expected result on this host. An injected copy failure
made the packaging command fail as required.

The optional portable-macOS check **failed**. The archive references
Homebrew's `libomp` and `libzstd` by absolute path. The local execution
therefore does not establish a standalone distribution. Bundle and relocate
these dependencies or review an explicit build configuration before shipping.
Hosted CI and release provenance gates remain outstanding.

```sh
python3 ci/verify_release_native.py /path/to/candidate.tar.gz --require-portable-macos
```

An alternate local build disabled OpenMP and zstd and set
`PE_SDL2_LIBRARY=OFF` to omit the SDL trainer GUI. With
`COPYFILE_DISABLE=1` during tar creation, the strict check passed for all
packaged Mach-O binaries and libraries, and the extracted `pokenum` ran.
The archive SHA-256 was
`72c9650295ed1a631bbfb390103e7239f58ca896e7364529d0a8858a938ad953`.
The 476-file archive also passed the notice-byte check.

The alternate configuration uses the release flags plus
`-DENABLE_OPENMP=OFF -DENABLE_ZSTD=OFF -DPE_SDL2_LIBRARY=OFF`. It omits
parallel OpenMP execution, compressed solver snapshots and the SDL trainer
GUI. The release workflow is unchanged. Choose and review a distribution
profile or dependency bundling approach before publication.

## Installed candidate evidence for dd373ba9

The [new evidence record](release-candidate-1.3.7-dd373ba9.json) binds
source `dd373ba9d2b742bafd0756a0ee5ff8b030a702c2` to a repaired
CPython 3.13 macOS ARM64 wheel and the pinned FPDB equity adapter.
The wheel SHA-256 is
`cfd61117963761897e59a0b830af69d36de873312cb392ec2a089d5eebb8badd`.
The installed extension hash and paths are in the record. The isolated
test run passed 38 tests and 697 subtests across multiway, range, 2-7
routing, explicit ranking and Short Deck profiles. The FPDB trial passed
the exact and three seeded weighted checks. The independent probe
evaluated generic Omaha routes and recorded the named five/six-card routes
as unsupported.

Build the pinned source with `uv build --wheel --python python3.13`,
repair with `delocate-wheel`, and install the repaired wheel into a
fresh virtual environment. Run the five test modules outside the checkout
with their test helper and `fixtures/wave1-ranking-v1.json` copied
alongside them. Run `ci/stabilization_candidate_probe.py` and
`ci/fpdb_candidate_trial.py` with that environment's interpreter.
The FPDB trial command and pinned source are documented above.

This evidence covers the isolated equity adapter on this host. Hosted
native CI, release archive portability for this revision, notices and
publication approval remain separate gates. No wheel has been published
and no consumer dependency has been changed.

## Installed and native evidence for de502670

The [installed evidence](release-candidate-1.3.7-de502670.json) covers
source `de502670bee9dab4a176afc2b0ab38db9558e68a` on macOS ARM64,
CPython 3.13.13. The repaired wheel SHA-256 is
`4735132dc1b9d751a866a5143eb32dfd6f452f720583388f383bc5281ab0ff5e`.
The installed extension SHA-256 is
`c323c316c5f7fb4800fb69c706fdf9e10188477a2a46537b95cccd05dd9cd4f7`.
The loaded wrapper and extension came from a fresh virtual environment
outside the checkout. The FPDB trial used the pinned equity adapter at
`f994fa512a4af6fda0c33a08413096a0b6d0c197`.

The copied installed tests passed 47 cases and 1,716 subtests. One external
oracle comparison was skipped because `POKEREVAL_ORACLE` was unset.
The independent ranking, range, multiway, 2-7 routing and Short Deck tests
ran. Named five/six-card Omaha routes remain unsupported as recorded in the
probe. The FPDB trial covered its isolated equity adapter and logging shim.

The macOS native release-profile archive SHA-256 was
`f31b628e7a74ae0c9d27c211f751098037d2010f82f0799d194e462959f67346`.
Its 514 members included 131 under `bin/` and 42 under `lib/`.
The extracted binary and notice checks passed on this host. An injected
copy failure returned a nonzero status. Strict portability failed because
the release-profile binaries refer to Homebrew libraries.

An alternate build with `-DENABLE_OPENMP=OFF -DENABLE_ZSTD=OFF
-DPE_SDL2_LIBRARY=OFF` produced archive SHA-256
`e9c7464c647fcb6b943a2c9ad047f2e7c45e36ba4c5437c403479ed8c58e8754`.
Its 506 members included 123 under `bin/` and 42 under `lib/`.
The binary, notices and strict portability checks passed. This profile
omits OpenMP, compressed snapshots and the SDL trainer GUI. The release
workflow now requires strict portability on macOS and blocks asset retention
when this profile fails. Publication remains blocked until dependencies are bundled.

To reproduce the installed evidence, build and repair the wheel as above,
install it in a fresh environment and run the copied test modules
`test_explicit_ranking_oracles`, `test_multiway_equity`,
`test_python_draw_oracles`, `test_python_low27_routing`,
`test_python_shortdeck_profiles` and `test_range_equity` with
`tests/fixtures/wave1-ranking-v1.json` alongside them. Save pytest's
`--junitxml` output and the probe and FPDB trial JSON files. Combine them
with `ci/collect_installed_candidate_evidence.py`.

From the next candidate on, the collector also requires
`test_python_split_draw`, so the installed set has seven modules and at least
55 test cases. The module covers the Badacey and Badeucey split profiles
after the Badeucey ace-high fix (#985). It guards against regressions only:
its v1.3.7 copy passes on a v1.3.7 wheel, which ranks Badeucey ace low. The
recorded evidence above used six modules and stays as recorded. The 1.3.6
baseline must be regenerated with the same seven modules, because the
collector requires identical baseline and candidate case sets. The 1.3.6
wheel has no split-draw API, so its split-draw cases are expected to fail.

The [seven-module baseline](release-candidate-1.3.6-e2ac55be-seven-modules.json)
was rebuilt from `e2ac55be773486728185649839ade7d296b48d24` with
`uv build --wheel --python python3.13` and repaired with delocate 0.13.0,
which bundles `libomp.dylib`. The repaired wheel has SHA-256
`20be1a5dc903fe6e8d826cf175f7c89f419d4c9466554bf1f008e677882bbafe`. This
differs from the earlier repaired wheel, but the loaded extension has the
same SHA-256 as before,
`8351086e1b07d4369d65df9cdf9bebf544f2664d9016ff5c0682d9b398bf3644`.
Of 55 cases, 20 passed, 29 failed, 5 crashed and 1 skipped. The 48 cases
shared with the six-module baseline kept their verdicts, and all 7 split-draw
cases failed. The probe failed as before. The FPDB trial also failed, now at
its Omaha5 check, which the current trial script runs before lowball27. Pass
this file to the collector with `--baseline`. The six-module baseline and its
rollback wheel stay as recorded.

Hosted CI, distribution-profile selection and publication remain open.
No release or consumer dependency was changed.

## Baseline comparison and rollback

The [v1.3.6 baseline](release-candidate-1.3.6-e2ac55be.json) was rebuilt
from `e2ac55be773486728185649839ade7d296b48d24` on macOS ARM64,
CPython 3.13 (`cpython-313-darwin`). Its repaired wheel
`pypoker_eval-1.3.6-cp313-cp313-macosx_27_0_arm64.whl` has SHA-256
`003c33b47d6b90a7b926d7e923dd0c9c82e7c1139ee1a33f31807cc3d0d91c93`.
The baseline JSON records the loaded paths and extension hash. Each baseline
case ran in a separate process to preserve results if the extension crashed.
Of 48 cases, 20 passed, 22 failed, 5 crashed and 1 skipped. The candidate
passed 47 and skipped the same external oracle case. The baseline probe
failed with an empty player range, and the FPDB trial failed its lowball27
routing check. The candidate passed both. The evidence JSON lists per-case
verdicts and binds the candidate JUnit to the loaded wheel and extension.

The isolated FPDB trial also confirms refusal of an unsupported Omaha5
game, an unknown game and duplicate cards. To roll back, restore the pinned
FPDB equity revision `f994fa512a4af6fda0c33a08413096a0b6d0c197` and
install the verified 1.3.6 wheel named above in the consumer environment.
Verify its SHA-256 against the retained baseline artifact before installing
and rerun the probe and trial. The local rebuilt wheel hash identifies the
tested artifact. A separately built wheel needs its own verification.

Run `ci/run_installed_candidate_tests.py` with the installed environment's
Python, `--wheel`, `--revision`, `--tests` pointing outside the checkout,
`--junit` and `--output` to bind candidate tests. For the baseline use
`--baseline` with `--probe-script`, `--trial-script` and `--fpdb-equity`.
Pass the resulting binding and baseline files to the evidence collector with
`--binding` and `--baseline`.

## Installed and native evidence for 7d16ba0c

The [installed evidence](release-candidate-1.3.7-7d16ba0c.json) pins
`7d16ba0cb61858de5018208b90f2d757782ec9a0` on macOS ARM64 with CPython
3.13. The repaired wheel SHA-256 is
`136ba868be87e7602e5d6ac98d2ae330a7de9691d3a859ed94fa326d2c3095c3`.
The installed extension SHA-256 is
`cac3d9f37c31f1bc8a1003af2af7d0619b1153abdde16b50f3a45b20b21e44d2`.
The isolated tests passed 47 cases and 1,716 subtests. One optional external
oracle case was skipped. The pinned FPDB equity trial passed.

Local native archives were assembled with the release workflow's file selection
and checked with the native and notice verifiers. The default profile archive
has SHA-256 `82e7638eee10e779120061995f3e7b2a5259c901137cbb8f021a07ccec475da3`.
It contains 514 members, including 131 binaries and 42 library entries.
The extracted binary and notice checks passed. Strict portability failed on
Homebrew OpenMP, zstd and SDL dependencies.

The alternate `-DENABLE_OPENMP=OFF -DENABLE_ZSTD=OFF -DPE_SDL2_LIBRARY=OFF`
archive has SHA-256
`33498b86e08b75a4ef037e91dc43983064a7a9a38f0a6c6e58159bc02a568892`.
It contains 506 members, including 123 binaries and 42 library entries.
The extracted binary, notices and strict portability checks passed. This
profile omits OpenMP, compressed snapshots and the SDL trainer GUI.

These are local artifacts for the pinned source. Hosted CI and a decision on
the distribution profile remain separate gates. No release was published and
no FPDB dependency was changed.

## Installed and native evidence for b9ba12e1

The [installed evidence](release-candidate-1.3.7-b9ba12e1.json) pins
`b9ba12e12048e3158b40b32e38504ec363a6e620` on macOS ARM64 with CPython
3.13. The repaired wheel SHA-256 is
`a77a5d385ed9189af8b80dcb940492d061c8426be07c5fd7847d044d88575a95`
and the extension SHA-256 is
`89e666258914ee88cf5613acb1a48ef7c972b0a8d6c18cc23952a9a6b936428d`.
The isolated suite passed 47 cases and 1,716 subtests, with one optional
external oracle skipped. The baseline verdicts are reused from the
7d16ba0c evidence. Additional installed PLO5/6, bounded sampling and
multiway oracle suites passed 9, 3 and 7 tests respectively.

The FPDB trial checks concrete PLO5/6 high and PLO5 Hi/Lo. Its former
unsupported-PLO5 check was updated after the named routes landed. Six-card
Hi/Lo remains unsupported in the pinned FPDB consumer and is explicitly
refused there. The native route has separate installed coverage.

The [portable native archive evidence](release-candidate-1.3.7-b9ba12e1-native.json)
records SHA-256 `7964f6eb3715d677969a72e93b102f64ca098116aa9f04e074c105cef4e2bf8f`.
The extracted binary, notices and strict portability checks passed. Injecting
a copy failure produced a nonzero exit and no archive. This local profile
omits OpenMP, compressed snapshots and the SDL trainer GUI.

Hosted CI for this SHA was still queued on 2026-12-30. Distribution-profile
selection, hosted checks and publication remain pending. The wheel used for
this evidence is the repaired artifact, so its hash differs from the raw
wheel used in the performance trials. Rollback remains the verified 1.3.6
procedure above.


## Hosted workflow snapshot for b9ba12e1

The [workflow snapshot](release-candidate-1.3.7-b9ba12e1-workflows.json)
records the GitHub Actions runs for the pinned candidate as observed on
2026-12-30 at 21:59 UTC. The macOS arm64 workflow
[was cancelled](https://github.com/jejellyroll-fr/poker-eval/actions/runs/52751795174)
and CI Pipeline, CMake Build and Install Test (Matrix) were queued.
The workflow gate therefore remains **unpassed**. Skipped capacity and stall
checks do not supply native build evidence. Local wheel and archive evidence
remains valid only for the artifacts described above. No release was published.

To refresh the snapshot, collect all pages for the same SHA from the
[Actions runs API](https://api.github.com/repos/jejellyroll-fr/poker-eval/actions/runs?head_sha=b9ba12e12048e3158b40b32e38504ec363a6e620&per_page=100).
The collector rejects incomplete or mixed-revision responses and requires
explicit workflow names. Its exit code is 2 while a named workflow has not
completed successfully. Workflow success alone does not establish job-level,
artifact, notice or distribution-profile readiness.

```sh
gh api 'repos/jejellyroll-fr/poker-eval/actions/runs?head_sha=b9ba12e12048e3158b40b32e38504ec363a6e620&per_page=100' > /tmp/runs.json
python3 ci/release_workflow_evidence.py /tmp/runs.json \
  --revision b9ba12e12048e3158b40b32e38504ec363a6e620 \
  --observed-at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  --require 'macOS arm64' --require 'CI Pipeline' \
  --require 'CMake Build' --require 'Install Test (Matrix)' \
  --output /tmp/workflow-evidence.json
```

## Installed and native evidence for 00f07d91

The [installed evidence](release-candidate-1.3.7-00f07d91.json) pins
`00f07d9144101999089d35fd5131d58bd898067f` on macOS ARM64 with
CPython 3.13. The repaired wheel SHA-256 is
`b43bb58aa360cb2048191fe69a2e75579a27036505590dabac381cc6dba30b77`.
The installed extension SHA-256 is
`d35426e82c9fe5b59cfe807f4234e646980279e67c7ec9311ab3af2a30138eca`.
The isolated suite passed 47 cases and 1,716 subtests, with one optional
external oracle skipped. The six test files match the earlier baseline
run byte for byte, so the recorded v1.3.6 verdicts are reused. The independent
probe and pinned FPDB equity trial passed on this same installed wheel.
The FPDB trial explicitly refuses six-card Hi/Lo.

The [native evidence](release-candidate-1.3.7-00f07d91-native.json) records
archive SHA-256
`c26e7483165eb37c120ef10a52b141574cafb093f36e3013d9f84f2c6ce18f5d`.
The extracted binary, notice check and strict portability check passed.
An injected copy failure returned a nonzero exit and produced no archive.
This local profile disables OpenMP, compressed snapshots and the SDL trainer
GUI. The default distribution profile still requires a separate decision.

The [workflow snapshot](release-candidate-1.3.7-00f07d91-workflows.json)
shows the four required workflows queued at observation time. The hosted
gate remains unpassed. These local results do not authorize a release or
an FPDB dependency change.

## Hosted gate refresh for 00f07d91

The [December 31 snapshot](release-candidate-1.3.7-00f07d91-workflows-20261231.json)
records all 36 runs returned for the exact candidate revision at 11:09 UTC.
The required [macOS arm64 run](https://github.com/jejellyroll-fr/poker-eval/actions/runs/52856698318)
completed with `cancelled`. CI Pipeline, CMake Build and Install Test (Matrix)
were still queued. The workflow gate remains unpassed. The prior snapshot is
retained for comparison. Local evidence does not replace these hosted checks.

## macOS retry for 00f07d91

The [retry snapshot](release-candidate-1.3.7-00f07d91-workflows-retry.json)
records the second attempt of the cancelled macOS arm64 run on the same
candidate SHA. At observation time the retry and the other three required
workflows were queued. The workflow gate remains unpassed. The previous
cancelled snapshot is retained, and no release is authorized by this retry.

## Hosted gate outcome for 00f07d91

The [January 1 snapshot](release-candidate-1.3.7-00f07d91-workflows-20270101.json)
records all 36 runs returned for the same pinned revision. The required
macOS arm64 workflow completed with failure. CI Pipeline, CMake Build and Install Test
(Matrix) also completed with cancellation. Subsequent capacity and stall
checks were skipped and provide no build evidence.

The workflow gate remains unpassed. The local artifact evidence above remains
scoped to its recorded artifacts. No release or tag is authorized by this
snapshot.

## Installed wheel verification for 128280f1

The [local evidence](release-candidate-1.3.7-128280f1.json) pins
`128280f1135fb25bdf416ea9a5ce98aabf0dd5f5` on macOS ARM64 with CPython 3.13.
The wheel repaired with delocate 0.13.0 has SHA-256
`315c98e0b2f78273a31bf689ae78bc31f57785784c66332966e8ff54886b11cc`.
The six copied installed-test modules ran outside the checkout. The report
contains 48 test cases, one skipped external oracle, and no failures or errors.
The installed probe and isolated FPDB trial passed, including the pinned
FPDB revision `f994fa512a4af6fda0c33a08413096a0b6d0c197`.

This evidence applies to the local repaired wheel and loaded extension only.
Hosted platform gates, native archive checks and the release decision remain
outstanding. No tag or release was published.

## Installed and native rehearsal for 0e9d140d

The [installed evidence](release-candidate-1.3.7-0e9d140d.json) binds the
repaired wheel and FPDB trial to `0e9d140d481f812ec6954b0d1cbbfaf8f2574f9c`.
On macOS ARM64 with CPython 3.13, 55 cases were collected, with one optional
oracle skipped and 1,716 subtests. The same cases on v1.3.6 produced 20 passes,
29 failures, five crashes and one skip. The wheel SHA-256 is
`fd465b6a41beac0c7e66bcc7c76c8f06816f5f55261ee156c60a9ce50ff795da`.
The pinned FPDB equity trial passed exact and weighted checks. Explicit wide
Omaha routes were evaluated by the independent probe on this candidate.

The [native rehearsal](release-candidate-1.3.7-0e9d140d-native.json) used
the release CMake flags with OpenMP, zstd and SDL2 enabled on this host.
Strict portability, runtime provenance and the extracted `pokenum` passed.
The binary-copy failure control returned nonzero without creating an archive.
The archive SHA-256 is
`e2f75bea96774e1858742b1c99916277a5de700959041ae185668a271629ef67`.

The [hosted snapshot](release-candidate-1.3.7-0e9d140d-workflows.json) records
three queued required workflows and a cancelled macOS ARM64 run. The hosted
gate remains unpassed. These local artifacts do not authorize a release,
an FPDB dependency change or support for other platforms. Re-run the hosted
gate and check the release notice and provenance requirements before deciding.

## Native archive rehearsal for 128280f1

The [local native evidence](release-candidate-1.3.7-128280f1-native.json)
records both macOS ARM64 profiles. The release-profile archive passed the
notice check and ran the extracted `pokenum` on this host. Injecting a
binary copy failure made the packaging command fail. Strict portability
failed on Homebrew dependencies, including `libomp`.

An experimental build with OpenMP, zstd and the SDL trainer GUI disabled
passed the strict portability and notice checks and ran the extracted binary.
That profile changes the available features. Choosing a distribution profile
and validating the other platforms remain open decisions.
