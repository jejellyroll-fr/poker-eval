# Licensing and downstream use

## Status

This document records the repository's current, evidence-backed licensing
position. It is an initial governance inventory, not legal advice, a relicensing
decision, or a grant of rights beyond the license texts and notices shipped
with the relevant material. No file is classified as BSD-only merely because
it is maintained in this repository.

## Repository license records

- [`LICENSE`](../../LICENSE) contains a BSD 3-Clause text naming jejellyroll-fr
  and 2025. Its presence does not establish that every tracked file is covered
  by that grant.
- [`LICENCE`](../../LICENCE) preserves the historical GPL-3.0-or-later record.
  Retain its notices and comply with obligations that apply to GPL-covered
  material and derivative works.
- The repository includes a Unity git submodule at `tests/unity`; its own
  license and notices must be reviewed at the checked-out revision.

Until file-level provenance is reviewed, consumers should preserve both
license files and all per-file and third-party notices. When the applicable
license for a file or combined distribution is uncertain, do not infer a
permissive grant; seek clarification from the maintainers and qualified counsel.

## Component inventory (initial, incomplete)

| Area | Evidence available in repository | Current classification | Follow-up |
| --- | --- | --- | --- |
| Legacy poker-eval code | `LICENCE`; Git history and upstream history require file-by-file comparison | GPL-3.0-or-later where covered by the historical grant; exact boundaries unresolved | Map files and modifications to upstream revisions and notices |
| Newer project code | `LICENSE` and later repository history | BSD-3-Clause only where the grant and authorship are verified; coverage unresolved | Review authors, commit history, imported code, and contributor grants |
| CMake targets and executables | Root `CMakeLists.txt`, `cmake/`, `src/`, `tools/`, `examples/` | Build and linking boundaries not yet legally classified | Map target sources, transitive dependencies, static/dynamic links, and install rules |
| Bindings and packages | `bindings/`, `pyproject.toml`, `conanfile.py`, `vcpkg.json` | Distribution contents and applicable notices not yet verified | Trace wheel, Conan, vcpkg, and native package contents |
| Tests, fixtures, benchmarks, research, docs | `tests/`, `benchmarks/`, `docs/`, `research/`, `notebooks/` | Mixed or unknown until reviewed; data and generated assets require separate provenance | Inventory licenses, sources, generated inputs, and exclusions |
| Unity submodule | `.gitmodules` points to ThrowTheSwitch/Unity | Third-party license applies at pinned revision | Record commit, license text, and notice propagation |

This table is a risk register, not a component license grant. In particular,
module, API, process, or packaging boundaries do not by themselves establish
that two works are legally independent.

## Distribution guidance

For source releases, preserve applicable license texts and copyright notices.
For binary distributions, include the notices and license texts required by
the applicable licenses in accompanying documentation or materials. Consumers
combining or distributing components must assess the applicable license terms
for the actual combination and distribution. Ordinary network use alone does
not create an automatic payment or source-delivery obligation under GPL or
BSD; AGPL and other terms require separate analysis if ever adopted.

No AGPL migration, commercial exception, dual-license offer, or retroactive
change is authorized by this document. Any such proposal requires verified
rights for all relevant contributions, a recorded decision, and qualified
intellectual-property legal review first.

## Review process

1. Record file or generated-artifact path, component, commit/upstream evidence,
   authors and notices, applicable license evidence, dependency relationships,
   distribution forms, reviewer, and unresolved questions.
2. Keep unknown/conflicting entries explicitly unresolved with an owner and
   remediation path; never fill gaps by inference from directory or date.
3. Preserve existing grants and third-party obligations. Obtain contributor
   consent where needed; a DCO or CLA does not retroactively transfer rights.
4. Update the inventory and matrix through review. Start any automated check in
   report-only mode with a reviewed baseline before considering enforcement.
5. Escalate proposed relicensing, commercial grants, or infringement claims to
   qualified counsel before publication or action.

## Open work

The repository-wide file/artifact inventory, provenance mapping, actual
build/link/package graph, SPDX/REUSE adoption, SBOM and release-notice audit,
CI regression fixtures, contributor policy, and strategy ADR are not complete.
This document intentionally does not claim that those acceptance criteria are
complete.
