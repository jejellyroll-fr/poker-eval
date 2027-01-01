# ADR: Component-level licensing strategy

- Status: Status quo retained; licensing blockers documented
- Date: 2026-12-13
- Related: [Issue 607](https://github.com/jejellyroll-fr/poker-eval/issues/607)

## Context

The repository contains both a BSD-3-Clause `LICENSE` dated 2025 and a
historical GPL-3.0-or-later `LICENCE`. The exact file, contribution, build,
link, and distribution boundaries have not yet been evidenced. A licensing
strategy that assumes ownership or legal separation before that work would
risk misrepresenting contributor or upstream rights.

The preserved 2008 correspondence records a move from GPL-2.0-only to
GPL-3.0-or-later, but at least one reply says the sender was unsure who all
contributors were. The historical baseline and Unity submodule revision are
identified; neither fact alone establishes complete rights coverage or
classifies current project files.

## Decision

Retain the existing license texts, notices, and previously granted rights
while the rights and boundary audit remains unresolved. Do not select a new
license for any component, make a commercial grant, apply AGPL, announce
relicensing, or claim that a component is independently BSD-eligible on the
basis of this ADR. The repository-level strategy is therefore the status quo
with the blockers below recorded; component-level decisions remain open.

## Candidate comparison (not a selection)

| Candidate | Adoption and interoperability | Reciprocity and hosted use | Commercial path | Unresolved prerequisite |
| --- | --- | --- | --- | --- |
| Preserve GPL-3.0-or-later for historical/derivative material | Compatible reuse requires downstream GPL obligations; may limit integration in proprietary trackers | Distribution of covered object code has corresponding-source conditions; ordinary use without conveying is generally treated differently from AGPL network interaction | Paid distribution/support can exist while respecting GPL; a separate exception requires sufficient rights | Exact historical file scope and 2008 contributor coverage |
| BSD-3-Clause for demonstrably independent material | Easiest permissive integration for FPDB-3, trackers, research and commercial solvers | No source reciprocity obligation in BSD itself; retain notices and disclaimer | Commercial integration allowed for material actually under the grant | Proof of independent authorship, authority to grant, and boundaries from GPL work |
| GPL-3.0-or-later for rights-cleared new modules | Supports scientific reuse under GPL-compatible terms; can complicate proprietary integration | Distribution reciprocity; no AGPL-style network clause | Services/support and compliant distribution remain possible; does not itself create a commercial exception | Rights clearance and combined-work/link analysis |
| AGPL-3.0 for rights-cleared new modules | Network reciprocity may deter proprietary SaaS adoption by poker trackers and solver operators | Section 13 adds source-offer obligations for modified versions used over a network | Commercial hosting remains possible subject to AGPL conditions; exceptions require rights clearance | Rights clearance, exact module independence, GPLv3 section 13 combination review |
| Commercial exception / dual licensing | Can support proprietary tracker/solver integration with explicit terms | Depends on the negotiated grant and any continuing open-source terms | Direct licensing revenue or customer-specific terms become possible | Complete rights chain, contributor authority/consent, and counsel review |

Stakeholder effects to resolve in the final decision: FPDB-3 interoperability
and external trackers generally value low-friction integration; scientific
users need reproducible source, datasets, and experiment provenance; commercial
solver users may need a negotiated integration path; SaaS operators need a
clear analysis of whether they convey a covered work or use modified AGPL
software over a network. No specific customer requirement or market evidence
has been collected, so these are decision factors rather than findings.

## Contributor-rights mechanisms

| Mechanism | Potential value | Limitation | Status |
| --- | --- | --- | --- |
| DCO | Lightweight sign-off and provenance statement on future contributions | Does not transfer copyright or retroactively clarify historical grants | Not adopted |
| CLA | Could grant additional rights for future dual licensing if drafted and signed | Adds legal/admin burden; does not supply rights to past contributions or third-party code | Not adopted; justified only if a dual-license model is selected |

Any future DCO/CLA proposal needs counsel review and explicit maintainer
approval. Neither is implied by this record.

## Rationale and consequences

This status quo preserves known records while provenance is established. It
does not determine which license applies to every file or resolve obligations
for any particular binary, wheel, container, downstream application, or hosted
service. Those require the actual shipped component graph and, where needed,
qualified intellectual-property legal review.

The legal texts require configuration-specific analysis. GPLv3 section 6
describes conditions for conveying object code, including corresponding
source; AGPLv3 section 13 addresses modified versions that support remote
network interaction. GPLv3 also contains a specific permission for combining
with an AGPLv3 work under its terms. These provisions do not classify this
repository's components or settle any particular deployment. See the
[GPLv3](https://www.gnu.org/licenses/gpl-3.0.html),
[AGPLv3](https://www.gnu.org/licenses/agpl-3.0.html), and
[BSD-3-Clause](https://opensource.org/license/bsd-3-clause) texts.

The recorded blockers are: unresolved file-level origin and rights for tracked
paths; historical contributor coverage concerns in the 2008 correspondence;
no clearance of later external contributions; incomplete generated-asset
lineage and full transitive dependency review (the four research-image SBOMs
now have 598 package observations and 529 scanner license leads, all still
unreviewed); research-container SBOMs are local snapshots and not
registry-image audits; release-profile target coverage is limited to one
Darwin host; and there is no qualified intellectual-property review. All 109
historical published GitHub release assets have now been
inventoried and their notice-file presence checked; SPDX inventories cover all
109 supported payloads. The audit found absent notices in the native archives,
wheels, and Debian package. Those published assets remain unchanged, so
remediation of their missing notices is still open. Before
any license change or commercial grant, maintainers must clear these blockers
and record reviewer approval, rationale, risks, and effective revision in a
superseding ADR. The candidate comparison above is not a license selection.
