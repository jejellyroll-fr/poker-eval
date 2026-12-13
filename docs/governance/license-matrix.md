# Component and distribution license matrix

Initial status as of 2026-12-13. The machine-readable register lists all
tracked files with `unreviewed` status. This matrix records evidence gaps; it
does not assign a license based on module boundaries. See
[licensing policy](licensing.md).

| Component / artifact | Source locations | License evidence | Distribution boundary | Status / next action |
| --- | --- | --- | --- | --- |
| Historical evaluator and derived code | `src/`, `include/` (file-level mapping pending) | `LICENCE` records GPL-3.0-or-later; historical upstream mapping not yet established | CMake targets, libraries, CLI, wheel | Unresolved boundary; compare file history and upstream revisions |
| Later independently authored code | All post-history files, not yet individually reviewed | `LICENSE` states BSD 3-Clause for its covered material | Same distributions may combine covered and unresolved material | No file-level BSD assertion until authorship/grants are verified |
| Solver, CFR and research | `src/`, `include/`, `research/`, `docs/cfr/` | Mixed/unknown pending provenance audit | Libraries, executables, research artifacts, possible hosted use | Review derivation, imported assets, contributors, generated material |
| CMake targets and executables | Root CMake adds `src/`, `tools/`, optional `tests/` and `bindings/` | Build and linking boundaries not yet legally classified | Installed public headers and exported targets; static C binding; Python extension; shared Java JNI library/JAR | Map target source lists, transitive dependencies, static/dynamic links, and release contents |
| Bindings and packaging | `bindings/`, `pyproject.toml`, `conanfile.py`, `vcpkg.json` | Component licenses and package notices not yet reconciled | Python wheel and native package | Inspect build manifests and packaged files; verify notice inclusion |
| Tests, Unity, benchmarks and fixtures | `tests/`, `benchmarks/`, `.gitmodules`; Unity gitlink `2b80d1a357271b20f15c9f2573ddab164a626132` | Unity upstream identified, license at pinned revision not inspected; other content unreviewed | Test/dev distributions and source archives | Inspect submodule license; audit fixture/data provenance |
| Docs, examples and notebooks | `docs/`, `examples/`, `notebooks/` | Not uniformly evidenced | Source archive and docs distribution | Audit third-party text, images, datasets and code snippets |

No combined-work compatibility, legal independence, or commercial licensing
conclusion has been made. Validate the precise shipped files for each release.
