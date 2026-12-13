# ADR: Component-level licensing strategy

- Status: Proposed, decision deferred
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

Defer selection among preservation of historical GPL terms, eligible BSD
licensing, GPL or AGPL for eligible new components, and alternative commercial
grants. Preserve all existing license texts, notices, and previously granted
rights. Treat unresolved files and combinations as unresolved; do not make a
commercial grant, apply AGPL, or announce relicensing on the basis of this ADR.

## Rationale and consequences

This status quo preserves known records while provenance is established. It
does not determine which license applies to every file or resolve obligations
for any particular binary, wheel, container, downstream application, or hosted
service. Those require the actual shipped component graph and, where needed,
qualified intellectual-property legal review.

Before a final decision, maintainers must review a complete provenance
inventory, component/dependency/distribution matrix, contributor-rights
evidence, and proposed strategy with qualified counsel. Record the selected
option, rejected alternatives, rationale, risks, approval, and effective
revision in a superseding approved ADR.
