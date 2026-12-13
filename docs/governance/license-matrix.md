# Component and distribution license matrix

Initial status as of 2026-12-13. This matrix records evidence gaps; it does not
assign a license based on module boundaries. See [licensing policy](licensing.md).

| Component / artifact | Source locations | License evidence | Distribution boundary | Status / next action |
| --- | --- | --- | --- | --- |
| Historical evaluator and derived code | `src/`, `include/` (file-level mapping pending) | `LICENCE` records GPL-3.0-or-later; historical upstream mapping not yet established | CMake targets, libraries, CLI, wheel | Unresolved boundary; compare file history and upstream revisions |
| Later independently authored code | All post-history files, not yet individually reviewed | `LICENSE` states BSD 3-Clause for its covered material | Same distributions may combine covered and unresolved material | No file-level BSD assertion until authorship/grants are verified |
| Solver, CFR and research | `src/`, `include/`, `research/`, `docs/cfr/` | Mixed/unknown pending provenance audit | Libraries, executables, research artifacts, possible hosted use | Review derivation, imported assets, contributors, generated material |
| Bindings and packaging | `bindings/`, `pyproject.toml`, `conanfile.py`, `vcpkg.json` | Component licenses and package notices not yet reconciled | Python wheel and native package | Inspect build manifests and packaged files; verify notice inclusion |
| Tests, Unity, benchmarks and fixtures | `tests/`, `benchmarks/`, `.gitmodules` | Unity is an external pinned submodule; other content unreviewed | Test/dev distributions and source archives | Record submodule SHA/license; audit fixture/data provenance |
| Docs, examples and notebooks | `docs/`, `examples/`, `notebooks/` | Not uniformly evidenced | Source archive and docs distribution | Audit third-party text, images, datasets and code snippets |

No combined-work compatibility, legal independence, or commercial licensing
conclusion has been made. Validate the precise shipped files for each release.
