# Proposed 1.3.7 candidate

This is preparation evidence for #796. No tag or release has been published.
The tested source is `2532bc88db71008e22e86c8d0f586508661efbc4`.
The documentation and artifact-retention changes follow that source revision.

## Local macOS ARM64 evidence

The host ran macOS 27.0.1 and CPython 3.13.13 with ABI
`cpython-313-darwin`. CMake used AppleClang 21. The wheel was built with
scikit-build-core 1.2.1, then repaired with delocate 0.13.0 to bundle libomp.
The wheel is tagged `macosx_27_0_arm64` and does not establish support for
older macOS versions or other architectures.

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
