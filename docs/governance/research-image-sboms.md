# Research image SBOM snapshots

These SPDX 2.3 documents inventory four locally built research images and
their Python and Debian OS packages. The Dockerfiles and requirement locks are
from commit `d87101c6e1d69c8323c225319fd8d962a1b0dad8`; each image was built
for `linux/amd64` from the pinned `python:3.8-slim` base at
`sha256:1d52838af602b4b5a831beb13a0e4d073280665ea7be7f69ce2382f29c5a613f`.
Syft 1.20.0 generated the SBOMs and SPDX Tools 0.8.5 validated them.

| Image | SPDX snapshot | Packages | SBOM created |
| --- | --- | ---: | --- |
| `ddcfr` | [`ddcfr.spdx.json`](research-image-sboms/ddcfr.spdx.json) | 235 | 2026-12-13 |
| `deep_cfr` | [`deep-cfr.spdx.json`](research-image-sboms/deep-cfr.spdx.json) | 125 | 2026-12-13 |
| `fictitious_play` | [`fictitious-play.spdx.json`](research-image-sboms/fictitious-play.spdx.json) | 119 | 2026-12-13 |
| `sequence_form` | [`sequence-form.spdx.json`](research-image-sboms/sequence-form.spdx.json) | 119 | 2026-12-13 |

The image package identifiers and digests are recorded in each SPDX document.
Syft license findings, including custom `LicenseRef` expressions, are
unreviewed leads; they do not establish license rights or compatibility.
The [license-leads register](research-image-license-leads.json) indexes all
598 package observations: Syft reported a license value for 529, and 69 remain
`NOASSERTION`. Each entry stays `unreviewed` with an owner and a verification
path. CI checks the register against these four snapshots, while the image
workflow retains a matching per-image leads report beside each newly generated
SBOM. This makes scanner output easier to review without treating it as a
verified license assignment.
Continue preserving the license files and notices present in the base image
and installed packages. These snapshots describe the exact local image builds,
not an image published to a registry. The
[`Research image SBOMs` workflow](../../.github/workflows/research-image-sbom.yml)
rebuilds and validates each image on relevant source changes and retains the
resulting SBOMs with the workflow run.
