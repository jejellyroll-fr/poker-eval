# Published release asset audit

## Inventory snapshot

The [machine-readable snapshot](release-artifact-inventory.json) was captured
from the public GitHub Releases API on 2026-12-13. It lists 9 published
releases, 109 published assets, and 295,973,713 bytes. The separate
[content audit](release-artifact-content-audit.json) records inspection of all
109 downloadable payloads. Rebuild it with
`python3 ci/release_artifact_content_audit.py --asset-directory /tmp/release-assets --output docs/governance/release-artifact-content-audit.json`.
SHA-256 matched the API digest for all 104 assets where one was provided; the
API supplied no digest for 5 assets. The snapshot does not include unpublished
drafts.

Presence checks found:

| Format | Count | Observed license / notice basenames |
| --- | ---: | --- |
| Native tar and ZIP archives | 51 | None of `LICENSE`, `LICENCE`, or `THIRD_PARTY_NOTICES.md` |
| Python wheels | 57 | `LICENSE` and `LICENCE`; no `THIRD_PARTY_NOTICES.md` |
| Debian package | 1 | No such files in the package payload; control metadata has no `License` field |

These are package-presence observations, not a legal conclusion about the
license that applies to any file. The Debian package contains the library
payload but no license or copyright documentation. Debian package contents
are read from the `data.tar` member in its ar container; SPDX generation does
not invoke an external package utility.

The release workflow checks each new archive's required notices against the
files at the release tag. CRLF and LF line endings are treated as equivalent.
Missing, duplicate, empty, or substituted notices fail validation before
publication. This check does not establish file-level rights or resolve
historical release contents.

## Historical artifact SBOMs

Conservative SPDX 2.3 inventories were generated for all 109 ZIP, tar, wheel,
and Debian package assets and passed SPDX Tools 0.8.5 validation. The documents
cover 16,508 files and are available in the
[historical SBOM bundle](historical-release-sboms-2026-12-13.tar.gz). Each file
license and copyright is `NOASSERTION`; these are byte inventories, not legal
classifications. For Debian packages, the filesystem payload is inventoried;
control metadata is not interpreted as evidence of file-level rights.

## Inspected v1.3.3 assets

These representative official release payloads were downloaded and inspected
locally. Checksums match the GitHub API values recorded in the snapshot.

| Asset | SHA-256 | Observed notices |
| --- | --- | --- |
| [Linux x86_64 native archive](https://github.com/jejellyroll-fr/poker-eval/releases/download/v1.3.3/poker-eval-v1.3.3-linux-x86_64.tar.gz) | `8595e4cc7861c81a3879742e88e945801c100eb4c098b3c38203c1df18f37ed8` | No `LICENSE`, `LICENCE`, or `THIRD_PARTY_NOTICES.md` entry found |
| [CPython 3.13 manylinux x86_64 wheel](https://github.com/jejellyroll-fr/poker-eval/releases/download/v1.3.3/pypoker_eval-1.3.3-cp313-cp313-manylinux_2_17_x86_64.manylinux2014_x86_64.whl) | `3b119fea9e7864dd1f12cc4367fb43e397b3c10a2fce1984437a1b636b7dc503` | `.dist-info/licenses/LICENSE` and `LICENCE` present; `THIRD_PARTY_NOTICES.md` absent. Wheel metadata declares `GPL-3.0-or-later`. |

The complete presence-check results for all assets are in the content audit
JSON. The existing releases are not modified by this change.

## Future release handling

The release workflow adds both license texts, third-party notices, policy,
component matrix, and downstream guide to native archives. It then downloads
the ZIP, tar, wheel, and Debian package assets uploaded for that tag, requires
`LICENSE`, `LICENCE`, and `THIRD_PARTY_NOTICES.md` in each, creates a
conservative SPDX 2.3 file inventory for each, validates it with SPDX Tools,
and attaches those inventories to the release. A missing notice or invalid
SBOM fails the final release job. Other future asset formats must be added to
the workflow and SBOM generator before they are covered.

This gate applies when the revised workflow is present at the released tag. It
does not repair historical assets or resolve the open file-level provenance,
dependency, and rights questions documented in the licensing policy.
