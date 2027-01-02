# Component and distribution license matrix

Initial status as of 2026-12-13. The machine-readable register lists all
tracked files with `unreviewed` status. This matrix records evidence gaps; it
does not assign a license based on module boundaries. See
[licensing policy](licensing.md).

| Component / artifact | Source locations | License evidence | Distribution boundary | Status / next action |
| --- | --- | --- | --- | --- |
| Historical evaluator and derived code | `src/`, `include/` (file-level mapping pending) | `LICENCE` records GPL-3.0-or-later; historical upstream mapping not yet established | CMake targets, libraries, CLI, wheel | Unresolved boundary; compare file history and upstream revisions |
| Core / legacy evaluation | `src/core/`, `include/poker_eval/core/`, legacy evaluator paths in `src/` | Historical GPL record; first-80-line scan and Git path comparison are leads only | `poker_core`, modular aggregate, C API and bindings | Per-file upstream mapping, modifications, and grant evidence unresolved |
| Equity | `src/equity/`, `include/poker_eval/equity.h` | No verified component-specific grant | `poker_equity`, aggregate library, Python/native consumers | Trace source/header dependencies and rights |
| Ranges | `src/range/`, `include/poker_eval/range.h` | No verified component-specific grant | `poker-eval-range`, solver/equity/engine consumers | Trace dependencies and rights |
| Distributions and tables | `src/distributions/`, generated/table sources under `src/utils/` | Generation inputs and historical file lineage unresolved | `poker_distributions`, evaluation targets and packages | Inventory generator, input sources, table ownership, and license |
| Game engine and betting | `src/engine/`, `src/games/`, public engine/game headers | Mixed/unknown | `poker_engine`, `poker_betting`, CLI and language bindings | Per-file provenance and target combination review |
| Economics and ICM | `src/economics/`, related headers | No verified component-specific grant | `poker_economics`, solver/tools and aggregate library | Per-file rights and dependencies unresolved |
| Solver / CFR | `src/solver/`, `include/poker_eval/solver/` | New research does not itself establish ownership of implementation or dependencies | `poker_solver`, engine, solver CLI and reports | Provenance, imported algorithms/code, and dependency review required |
| GPU | `src/gpu/`, `gpu/`, GPU headers | Optional CUDA/OpenCL/HIP/Metal dependencies and file rights unresolved | Optional GPU library/modules | Build-option-specific dependency and notice audit |
| OFC | `src/ofc/`, OFC headers | No verified component-specific grant | `poker_ofc`, aggregate library and tools | Trace overlap with historical evaluator and dependencies |
| Utilities | `src/utils/`, `tools/`, `scripts/` | Mixed/unknown; generated assets need separate evidence | Libraries, CLI tools, build and release scripts | File-level history, generated inputs, and third-party snippets |
| Bindings | `bindings/c/`, `bindings/python/`, `bindings/java/`, `bindings/csharp/`, `bindings/c++/`, `bindings/cython/` | No independent license assignment implied by language boundary | Static C API, Python extension/wheel, Java JNI/JAR, other optional bindings | Audit source, native links, package payloads, and notices per binding |
| Generated artifacts and datasets | Tracked table/baseline files in `src/`, `benchmarks/`, `research/`, `notebooks/` | Origin/generator/input license and copyright unresolved | Compiled library tables, research/benchmark packages and reports | Identify every generator/version/input and third-party dataset grant |
| Later independently authored code | All post-history files, not yet individually reviewed | `LICENSE` states BSD 3-Clause for its covered material | Same distributions may combine covered and unresolved material | No file-level BSD assertion until authorship/grants are verified |
| Solver, CFR and research | `src/`, `include/`, `research/`, `docs/cfr/` | Mixed/unknown pending provenance audit | Libraries, executables, research artifacts, possible hosted use | Review derivation, imported assets, contributors, generated material |
| CMake targets and executables | Root CMake adds `src/`, `tools/`, optional `tests/` and `bindings/`; [baseline graph](cmake-target-graph.json) records 48 targets / 350 source entries; [Darwin release-profile graph](cmake-target-graph-release-macos-arm64.json) records 185 targets / 527 source entries / 1,109 target edges; [source-area crosswalk](cmake-source-area-coverage.json) maps graph sources to the provenance register | Target/link edges describe build structure, not legal independence; boundaries remain unclassified | Installed public headers and exported targets; static C binding; Python extension; shared Java JNI library/JAR | Crosswalk maps 332 distinct tracked source paths in baseline and 451 in the Darwin profile; 58 additional generated/external paths appear in the Darwin profile. Release-profile graph used examples, C/Python bindings and GPU; OpenCL/Metal/OpenMP found, CUDA/HIP unavailable. Other OS/toolchains and runtime redistribution remain unaudited |
| Observed native target edges | CMake Graphviz output from Apple arm64, shared-library configuration; tests/examples/bindings/GPU disabled; OpenMP/ZLIB/ZSTD found | Link edges show build combination only, not legal independence | `poker_distributions → poker_core,poker_equity`; `poker_equity → poker_core,poker_games,poker_utils,OpenMP,m`; `poker-eval-range → poker_core,poker_distributions,poker_equity`; `poker_engine → poker_core,poker_equity,poker_games,poker_economics,poker_solver,OpenMP,ZSTD,m`; `poker_solver → poker-eval-range,poker_core,poker_equity,OpenMP,ZLIB`; `poker_betting → poker_engine`; `poker_ofc → poker_core,poker_engine,poker_utils,m`; aggregate `poker_eval_modular` links all modular targets | Re-run per release configuration, platform, binding, GPU option and BUILD_SHARED_LIBS choice; audit exact sources and redistributable runtime libraries |
| Bindings and packaging | `bindings/`, `pyproject.toml`, `conanfile.py`, `vcpkg.json` | Component licenses and package notices not yet reconciled | Python wheel/source archive and native packages | Local macOS arm64 wheel and sdist contain LICENSE, LICENCE, and THIRD_PARTY_NOTICES.md; SPDX archive SBOMs for those plus the Darwin CPack TGZ validate, with licenses left `NOASSERTION`; verify other release variants |
| Published GitHub releases | [Release inventory and content audit](release-artifact-audit.md); 9 releases, 109 assets | All 51 native tar/ZIP archives omit license/notice files; all 57 wheels include LICENSE and LICENCE but omit THIRD_PARTY_NOTICES.md; one Debian package omits them and has no `License` control field | Native archives, Python wheels, and one Debian package attached to GitHub Releases | SPDX 2.3 inventories for all 109 ZIP/tar/wheel/Debian assets validate; all file licenses remain `NOASSERTION`. Existing release contents are unchanged; future release assets receive notice gates and attached SBOMs |
| Package metadata | `pyproject.toml` declares GPL-3.0-or-later and includes both license files; `conanfile.py` and `vcpkg.json` had declared BSD-3-Clause repository-wide | Conflicting package-level assertions do not prove file-level scope | Python wheel/sdist, Conan, vcpkg | Conan and vcpkg metadata changed to `NOASSERTION`; verify tooling accepts it and resolve package expressions after rights review |
| Build dependencies | 98 configured dependency/image declarations, including CMake packages, the Python 3.8 slim base image pinned by digest, Syft 1.20.0, and four research locks with 82 unique Python packages across 102 lock entries | Declarations, constraints and locked names/versions are recorded where present; dependency license texts, OS-level/transitive resolution and whether binaries are redistributed remain unreviewed | Static/shared library, CLI, wheel, JNI, optional GPU, and research containers | Review each dependency license/notice and resolve per-build transitive dependencies |
| Research containers | `research/{ddcfr,deep_cfr,fictitious_play,sequence_form}/Dockerfile` and adjacent `requirements.lock` | Docker base is Python 3.8 slim pinned by digest; Python packages are version-pinned, but licenses still need review | Four research-only images; no core release container found in tracked paths | [Four validated local SPDX snapshots](research-image-sboms.md); `.github/workflows/research-image-sbom.yml` rebuilds each as linux/amd64, scans complete OS/Python layers with Syft 1.20.0, validates SPDX 2.3 and retains SBOMs as workflow artifacts; review detected license data and preserve base-image notices |
| Tests, Unity, benchmarks and fixtures | `tests/`, `benchmarks/`, `.gitmodules`; Unity gitlink `2b80d1a357271b20f15c9f2573ddab164a626132` | Unity's `LICENSE.txt` at pinned revision identifies MIT; other content unreviewed | Test/dev distributions and source archives | Preserve Unity MIT notice; audit fixture/data provenance |
| Docs, examples and notebooks | `docs/`, `examples/`, `notebooks/` | Not uniformly evidenced | Source archive and docs distribution | Audit third-party text, images, datasets and code snippets |

No combined-work compatibility, legal independence, or commercial licensing
conclusion has been made. Validate the precise shipped files for each release.

## Trace provenance through configured targets

For a review of a particular target, use the configured graph and the file
inventory together.

```sh
python3 ci/target_provenance_report.py --profile darwin-release \
  --target poker_solver --target poker_engine --output /tmp/target-provenance.json
```

The report lists reachable targets, a shortest dependency path, distinct source
files, their review status and remediation, and edges absent from the graph.
Shared source paths are counted once per requested target. Use `baseline` for
the other pinned configuration. Unknown target names are rejected.

CMake dependency edges can include build-order dependencies and omit imported
or runtime libraries. The report covers only sources in that profile, and does
not determine what is linked or shipped. Review headers, package payloads,
runtime dependencies and grants separately. Unreviewed sources do not receive
a license expression from the repository-level license texts.

## Installed wheel inventory

The [SPDX inventory](installed-wheel-1.3.8-15b4ea9d.spdx.json) covers the
repaired macOS ARM64 CPython 3.13 wheel from source `15b4ea9d`. The
[verification record](installed-wheel-1.3.8-15b4ea9d-verification.json)
binds its SHA-256 to the installed-wheel evidence in [PR 1256](https://github.com/jejellyroll-fr/poker-eval/pull/1256).
The wheel RECORD, project notice bytes, all SPDX file checksums and the loaded
wrapper and extension hashes were checked. File and package licenses remain
`NOASSERTION`. This check does not establish copyright or redistribution rights.

With the original repaired wheel and installed evidence file, run

```sh
python3 -m ci.verify_candidate_sbom \
  --wheel /path/to/pypoker_eval-1.3.8-cp313-cp313-macosx_27_0_arm64.whl \
  --sbom docs/governance/installed-wheel-1.3.8-15b4ea9d.spdx.json \
  --evidence /path/to/installed-evidence.json --notice-root .
```

A rebuilt wheel may have different bytes. Generate a new SBOM and installed
evidence for that artifact. Other platforms and the native release archives
require their own inventories and notice checks.
