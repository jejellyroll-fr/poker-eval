# Downstream licensing guide

This guide describes what maintainers can currently substantiate. It does not
replace the license text or provide legal advice. See the [component
matrix](license-matrix.md) for the unresolved file scope.

## Which terms apply?

The repository includes a historical GPL-3.0-or-later record (`LICENCE`) and a
BSD-3-Clause text (`LICENSE`). These texts are not blanket proof that each
file is dual-licensed. For a particular file or release, consult its notices
and provenance record. If the record says `unreviewed` or `NOASSERTION`, ask
the maintainers for clarification and do not infer a permissive grant.

Consumers of legacy poker-eval 138.0 should retain its GPL-3.0-or-later terms
and notices for that code and its derivatives. The modern repository grew
from that code; its later modules, APIs, bindings, generated tables, and
research files need per-file provenance review before being treated as
independent or BSD-only. A renamed or rewritten path is not by itself proof of
independent authorship.

## Source, binaries, wheels, and packages

When distributing source, binaries, wheels, or native packages, preserve the
license texts and copyright/third-party notices that apply to the included
components. For GPL-covered object code, GPLv3 section 6 sets conditions for
providing corresponding source. This repository does not yet verify every
release artifact or resolve which files are GPL-covered; check the actual
release manifest and qualified advice before distribution. The local CMake,
wheel, sdist, and CPack checks documented in the policy cover only the tested
configurations.

Ordinary network use of a GPL program, by itself, is not a general source
publication or fee trigger. AGPL has additional network-interaction terms,
including section 13; no AGPL license has been applied here. Whether a hosted
service conveys a covered work or uses a modified AGPL work is fact-specific.
See the [GPLv3 text](https://www.gnu.org/licenses/gpl-3.0.html),
[AGPLv3 text](https://www.gnu.org/licenses/agpl-3.0.html), and obtain legal
advice for a concrete deployment.

## Commercial use and enquiries

The BSD text permits commercial use for files actually covered by that grant,
subject to its conditions. GPL-covered distributions remain subject to the
GPL; the maintainers cannot offer an exception for third-party code without
sufficient rights from its holders. No commercial license, dual-license
offer, support commitment, or royalty policy is currently approved by this
repository. Do not promise one on the project's behalf.

For a licensing question, open a GitHub discussion or issue with the exact
release, file paths, and intended use. Do not post confidential business or
personal information publicly. Maintainers should arrange a private contact
channel before requesting sensitive information. Record the request, relevant
versions, component set, distribution or hosting model, and resolution in a
restricted maintainer record; obtain qualified intellectual-property review
before issuing a commercial grant or legal position.

## Downstream reuse concerns

Use a non-accusatory process: preserve public evidence and exact versions;
identify the actual distributed or hosted components; compare their notices
and source availability; ask the downstream party for clarification privately
where possible; record the response; and consult qualified counsel before
making a public infringement claim or enforcement decision. Do not infer
misuse from a product name, API similarity, or use of poker algorithms alone.
