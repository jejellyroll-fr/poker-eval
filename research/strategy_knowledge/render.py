"""Deterministic offline renderers and a guarded optional pedagogy port."""

from __future__ import annotations

import re
from typing import Any, Mapping, Protocol

from .domain import BundleError, verify_bundle


class PedagogicalRenderer(Protocol):
    def explain(self, *, profile: str, scope: Mapping[str, Any], metrics: list[Mapping[str, Any]]) -> str:
        """Return conceptual wording only; numeric claims stay in the template."""


def _metric_index(bundle: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {str(item["metric"]): item for item in bundle["metrics"]}


def render_template(bundle: Mapping[str, Any], profile: str = "one_page_summary") -> str:
    verify_bundle(bundle)
    if profile not in bundle["reporting"]["profiles"]:
        raise BundleError("unsupported rendering profile")
    context = bundle["context"]
    metrics = _metric_index(bundle)
    lines = [
        "Strategic knowledge bundle",
        f"Context: {context['decision_context_hash']}",
        f"Variant: {context['variant_id']}; street: {context['street_id']}; "
        f"acting seat: {context['acting_seat']}",
        f"Actions: {', '.join(a['descriptor'] for a in context['legal_actions'])}",
        f"Rows: {metrics['rows_expected']['value']} expected; "
        f"{metrics['rows_positive_reach']['value']} positive reach; "
        f"{metrics['rows_zero_reach']['value']} zero reach.",
        f"Conditional EV coverage: {metrics['conditional_ev_row_coverage']['value']} by rows; "
        f"{metrics['conditional_ev_reach_coverage']['value']} by reach weight.",
        f"Mean local regret on covered positive reach: "
        f"{metrics['mean_local_regret_when_covered']['value']} "
        f"{metrics['mean_local_regret_when_covered']['units']}.",
        "Global exploitability certificate: unsupported.",
        f"Transfer beyond this decision context: {bundle['scope']['transfer']}.",
        f"Holdout scope: {bundle['scope']['holdout']}",
    ]
    if profile == "detailed_study_guide":
        lines.extend([
            "",
            "Evidence notes:",
            "- Zero-reach rows remain in the evidence and are excluded from weighted metrics.",
            "- Rows with missing conditional EV are retained and never imputed.",
            "- Local regret is max(action EV) minus the source mixed-action EV.",
            f"- Reach denominator: {metrics['reach_weight_sum']['value']} "
            f"({metrics['reach_weight_sum']['units']}).",
            f"- EV denominator: {metrics['conditional_ev_reach_weight']['value']} "
            f"positive reach weight with complete conditional action EV.",
            f"- Rule exceptions: {len(bundle['validated_rule']['exceptions'])}.",
            f"- Action vocabulary: {bundle['feature_schema']['revision']}.",
            "",
            "Deterministic examples:",
        ])
        for label in ("high_reach", "high_local_loss", "frequency_vs_ev_counterexample", "near_indifference"):
            examples = bundle["examples"][label]
            if examples:
                row = examples[0]
                lines.append(
                    f"- {label}: evidence {row['evidence_id']}, row {row['row_index']}, "
                    f"reach {row['reach_weight']}, EV {row['ev_status']}, "
                    f"included in weighted aggregates={row['included_in_weighted_aggregates']}."
                )
    return "\n".join(lines) + "\n"


_UNSUPPORTED = re.compile(
    r"\b(proves?|guarantees?|globally exploit|exploitability|optimal|equilibrium)\b|\d",
    re.IGNORECASE,
)


def render_pedagogical(
    bundle: Mapping[str, Any], profile: str, renderer: PedagogicalRenderer | None,
) -> str:
    """Use optional conceptual prose only when it contains no factual claim.

    All values and guarantees remain in the deterministic template. If a mock,
    replay, or optional model returns numeric/factual assertions, discard it.
    """
    baseline = render_template(bundle, profile)
    if renderer is None:
        return baseline
    try:
        prose = renderer.explain(profile=profile, scope=bundle["scope"], metrics=bundle["metrics"])
        if not isinstance(prose, str) or _UNSUPPORTED.search(prose):
            raise BundleError("pedagogical rendering contains an unsupported factual claim")
        return baseline + ("\nPedagogical note:\n" + prose.strip() + "\n" if prose.strip() else "")
    except Exception:
        return baseline
