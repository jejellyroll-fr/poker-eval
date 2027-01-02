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
- The repository includes the Unity git submodule at `tests/unity`; its pinned
  MIT notice is recorded separately in `THIRD_PARTY_NOTICES.md`.

Until file-level provenance is reviewed, consumers should preserve both
license files and all per-file and third-party notices. When the applicable
license for a file or combined distribution is uncertain, do not infer a
permissive grant; seek clarification from the maintainers and qualified counsel.

## Component inventory (initial, incomplete)

The machine-readable register records 5,616 Git-tracked paths and groups
them into nine broad review families and directory-derived source areas (such
as core evaluation, equity, solver/CFR, GPU, bindings, and research), each with
path counts, owners, and remediation steps. CI checks that those counts and
names match the per-file classifications. These groupings support review
navigation and do not establish legal components. Every poker-eval per-file,
family, and source-area record remains `unreviewed`; generated categories and
Git path addition dates are not license assignments. The Unity gitlink is pinned to
`2b80d1a357271b20f15c9f2573ddab164a626132` (`.gitmodules` names the upstream
repository). Its `LICENSE.txt` at that revision identifies the MIT License
and names Mike Karlesky, Mark VanderVoord, and Greg Williams. This evidence
applies to the Unity submodule only.

The latest scope refresh preserved existing entries and added 3,670 unreviewed
paths. Their headers were scanned, but their historical lineage remains
unassessed. Run `python3 ci/licensing_inventory.py --refresh-inventory` to
update scope while preserving existing reviews. Manifest validation errors fail
CI. New or removed paths and unrecorded dependencies remain informational until
the corresponding review process is approved.

The earlier 1,947-path inventory's first-80-line scan found copyright-like headers in 237 tracked
files and no SPDX identifier headers; five paths were non-text/unreadable.
The rename-aware Git comparison to the identified upstream merge-base found
89 candidate renames/copies, 9 same-path modifications, 1,836 additions, and
1 unmatched path in the current tree. Git also reports 166 upstream paths
absent from the current tree. These similarity-based results are leads for
human review, not legal derivative-work findings; a Git “addition” does not
establish independent authorship or non-derivation. Each current path now has
the observed commit count and up to 10 recent commit hashes and author names.
This current-path history does not follow every older rename. Commit authors
are evidence of repository history, not proof of copyright ownership.

`git shortlog -sn --all` reports multiple author-name spellings and automation
identities in available refs. Names are not canonicalized by `.mailmap` (none
is currently tracked), and commit author metadata alone cannot identify all
copyright holders, committer-authored changes, external contributors, or
consent. This is not a contributor-rights clearance.

| Area | Evidence available in repository | Current classification | Follow-up |
| --- | --- | --- | --- |
| Legacy poker-eval code | `LICENCE`; Git history and upstream history require file-by-file comparison | GPL-3.0-or-later where covered by the historical grant; exact boundaries unresolved | Map files and modifications to upstream revisions and notices |
| Newer project code | `LICENSE` and later repository history | BSD-3-Clause only where the grant and authorship are verified; coverage unresolved | Review authors, commit history, imported code, and contributor grants |
| CMake targets and executables | Root `CMakeLists.txt`, `cmake/`, `src/`, `tools/`, `examples/` | Build and linking boundaries not yet legally classified | Map target sources, transitive dependencies, static/dynamic links, and install rules |
| Bindings and packages | `bindings/`, `pyproject.toml`, `conanfile.py`, `vcpkg.json` | Distribution contents and applicable notices not yet verified | Trace wheel, Conan, vcpkg, and native package contents |
| Tests, fixtures, benchmarks, research, docs | `tests/`, `benchmarks/`, `docs/`, `research/`, `notebooks/` | Mixed or unknown until reviewed; data and generated assets require separate provenance | Inventory licenses, sources, generated inputs, and exclusions |
| Unity submodule | `.gitmodules` and pinned `tests/unity/LICENSE.txt` | MIT at the recorded gitlink SHA | Preserve MIT notice; audit other tests and fixtures |

This table is a risk register, not a component license grant. In particular,
module, API, process, or packaging boundaries do not by themselves establish
that two works are legally independent.

Package metadata also needs reconciliation: `pyproject.toml` declares
GPL-3.0-or-later and includes both license files, while the Conan recipe and
vcpkg manifest had declared repository-wide BSD-3-Clause. Those declarations
are now `NOASSERTION` pending review. CMake install rules include both license
texts, third-party notices, policy, matrix, and downstream guide. CPack's
installer notice points to `THIRD_PARTY_NOTICES.md`, while its payload includes
both full license texts; the notice is not presented as a substitute for
either full text. These packaging changes preserve the records and disclose
unresolved scope; they do not choose a license for the combined work.

A local Python wheel build and source archive build succeeded. Inspection
confirmed that `LICENSE`, `LICENCE`, and `THIRD_PARTY_NOTICES.md` are present
under the wheel's `dist-info/licenses/` directory and at the root of the sdist.
This verifies one macOS arm64 wheel and one source archive configuration only.
An audit of published GitHub release assets is recorded in the
[release asset audit](release-artifact-audit.md): two sampled v1.3.3 assets
have missing notices. The snapshot catalogs all 9 published releases and 109
assets, but only those two asset payloads have been inspected so far.

The generated CPack TGZ archive was also inspected and contains the two
license texts, `THIRD_PARTY_NOTICES.md`, and the installed licensing policy.
The downstream guide and component matrix are included in installed CMake
packages. This check covers the local Darwin TGZ/STGZ configuration only;
platform-specific installers and third-party containers still require their
own release checks.

`ci/artifact_sbom.py` now creates a conservative SPDX 2.3 inventory from the
contents of ZIP and tar artifacts, including checksums for each archived file
and the artifact itself. Archived symlinks are recorded as `OTHER` entries
with their target path. Licenses and copyright remain `NOASSERTION`; the
generator does not infer a file's license from package metadata. SBOMs for the
locally built wheel (8 files), sdist (1,247 files), and Darwin CPack TGZ (702
files) validate with SPDX Tools 0.8.5. CI also builds the exact commit's Git
source archive, generates its SBOM, and validates the SPDX document. These
inventories describe archive contents; they do not resolve dependency licenses
or container base/OS layers. The `Research image SBOMs` workflow builds the four
locked research images as `linux/amd64`, scans their complete image layers
(including the base OS) with Syft 1.20.0, validates SPDX 2.3, and retains each
SBOM as a workflow artifact. This platform is required by the pinned NVIDIA
CUDA wheels: a local arm64 build fails because their pinned version is not
available for that architecture. A local amd64 `ddcfr` build succeeded; its
Syft SBOM validates and lists 235 packages. All four local amd64 research
images built and their SBOMs validate; package counts and SPDX snapshots are
recorded in the [research image SBOM register](research-image-sboms.md).
Scanner-reported licenses are review leads, not verified legal determinations.

Two CMake file API snapshots record configured target graphs. The baseline
links 48 targets to 350 source entries for an Apple arm64 shared build with
tests, examples, bindings, and GPU disabled. The release-profile graph links
185 targets to 527 source entries and 1,109 target edges for a Darwin arm64
Release/shared configuration with examples, C and Python bindings, and GPU
support enabled. OpenCL, Metal, and OpenMP were found; CUDA and HIP were
unavailable on this host. These are concrete build graphs, not legal
independence findings or complete coverage of every OS, toolchain, optional
binding, or redistributed runtime. See the [baseline](cmake-target-graph.json)
and [release-profile graph](cmake-target-graph-release-macos-arm64.json). The
[source-area crosswalk](cmake-source-area-coverage.json) maps tracked files in
each target to the provenance register: 332 distinct tracked paths appear in
the baseline and 451 in the Darwin release profile, with 58 generated or
external source paths in the latter. CI checks the crosswalk against the
committed graphs and path classifications. Paths absent from one profile may
be headers, data, optional targets, or disabled features; omission does not
establish a licensing boundary.

The root CMake configuration adds `src/`, `tools/`, `tests/`, and optional
`bindings/` subdirectories. It installs public headers and exports CMake
targets; the C binding defines a static `poker_eval_api`, the Python binding
builds `pypokereval`, and the Java binding builds a shared JNI library and
installs a JAR. These are build/package boundaries observed in CMake, not
conclusions about independent copyright works or license compatibility.

## Distribution guidance

For source archives, CI compares the bytes of each required notice against
the checked-out reference using `--notice-root .`. Missing, duplicate, linked,
empty or altered notices fail this check. Other artifact formats can use the
same option when their notices are expected to match the reference exactly.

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

## Release gate (initial report-only phase)

| Finding in a proposed release | Required action before publishing that artifact |
| --- | --- |
| Included file/component has unknown or conflicting license/provenance evidence | Hold that artifact or exclude the unresolved component with a recorded technical/legal basis; do not silently assume BSD coverage |
| Required third-party license text or notice is absent | Hold the artifact until the notice is included and verified |
| Binary distribution cannot identify its corresponding source and notices for GPL-covered material | Hold that binary release until the applicable GPLv3 conveyance path is reviewed and satisfied |
| Proposed AGPL component, alternative commercial grant, or dual-license offer lacks rights clearance | Do not publish the offer or ship the change pending qualified legal review and an approved ADR |
| CI inventory drift or a new dependency is reported | Reviewer must update the inventory or add a named, scoped exception with evidence and expiry/review owner; a warning must not be silently waived |

Manifest drift and dependency findings remain report-only because the rights
baseline has not been reviewed. The release workflow separately blocks
publication of newly built archives and wheels until required notices are
present and their SPDX 2.3 inventories validate; build outputs stay as workflow
artifacts until those checks pass. This packaging gate verifies notice presence,
not whether a notice legally applies or whether the underlying component has
cleared rights review. An exception cannot supply missing rights; unresolved
high-risk components may still need to be held out of a release entirely.

## Open work

The tracked-path inventory exists, but its per-file records are unreviewed.
The release workflow now stages newly built native archives and wheels as
workflow artifacts, checks notices and validates SPDX 2.3 inventories, then
attaches the artifacts and their SBOMs to the release only after those checks
pass. Both license texts and third-party notices are included in native
archives and configured as Python wheel license files. All 109 historical
published assets were inspected for notice files;
SPDX inventories were generated and validated for those same 109 ZIP, tar,
wheel, and Debian package assets. Existing published releases are unchanged.
The four research image SBOMs are generated and retained by CI when the
workflow runs. A companion register now indexes 598 package observations and
529 scanner-reported license values; all remain unreviewed, and base-image
notices need human review. The declarative scan records
98 configured dependency/image declarations, including the digest-pinned
Python base and Syft scanner, plus 82 distinct
versioned Python distributions across four research image locks. Dependency
licenses and transitive operating-
system layers remain unaudited. Target-level transitive dependency/link/
package contents need a full audit. REUSE adoption, remediation of missing
notices in historical releases, review of the recorded asset findings,
contributor policy evaluation, and qualified legal review remain open.
The CI check reports tracked-path drift and validates explicit unresolved
status in report-only mode; it is not a license scanner and does not assert
correctness of any license assignment.
The provenance manifest now has a `dependency_exceptions` register. It is
currently empty. Any approved entry must identify an exact dependency and
version/constraint set, rationale, evidence, reviewer, approval date, and
expiry; CI prints active exceptions and reports expired or out-of-scope drift.
An exception records a review decision about inventory drift only and cannot
establish a license grant or clear an unresolved rights risk.

## Pull request provenance reports

The licensing inventory workflow retains a JSON report for each pull request.
It compares the exact base and head commits and lists new, changed and removed
paths. A recorded path still needs review when its content changes, even if
the inventory previously marked it reviewed. Removed paths need a check for
distribution notices. The report makes no determination of rights and does not
approve a license or block a merge.

Run `python3 ci/license_change_report.py --base BASE_COMMIT --head HEAD_COMMIT
--output report.json` with full commit IDs available locally. Review the
reported paths against their history, notices and distribution role. The
inventory and report do not replace qualified review of uncertain rights.

Artifact SBOM generation validates and normalizes archive file paths before
checking notices. It rejects traversal, Windows drive paths, ambiguous tar
backslashes and duplicate normalized paths. ZIP backslash separators are
converted to slashes for compatibility with Windows archives.

## macOS bundled runtime provenance

The macOS release packager records supported external runtimes in
`share/runtime-provenance.json`. Each entry identifies the Homebrew formula,
the SHA-256 of the source library before relocation, the SHA-256 of the
distributed library after signing, and the paths and SHA-256 hashes of its
copied notices. The release verifier checks the archive against the manifest
and rejects missing or altered runtime files and notices. The macOS release
rehearsal exercises this check on both architectures.

The source hash records the input observed by the packager. It does not
independently authenticate the upstream source or establish rights. The copied
notices and manifest support review of the distributed artifacts and do not
resolve the repository-wide licensing questions above.

## Wheel file integrity

When generating an artifact SBOM for a wheel, the release check verifies
every distributed file against the wheel's `RECORD` hash and size. Missing,
duplicate, unlisted or altered files fail the check. The `RECORD` file itself
has no hash, and optional `RECORD.jws` and `RECORD.p7s` signatures are excluded
from this check. The check does not authenticate signatures or establish
license ownership. Notice comparison and provenance review remain separate.
