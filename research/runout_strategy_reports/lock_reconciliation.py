"""Reconcile paired river exposure with the #790 selection projection.

The projection must explicitly declare joint exact-bet exposure probabilities.
Detached transaction receipts never establish live CFR enforcement.
"""
from collections import defaultdict
from dataclasses import asdict, replace
from math import fsum

from research.runout_locks.manifest import audit_manifest
from research.runout_locks.selector import resolve
from research.strategic_constraints.analysis_contract import CARD_RANKS, CARD_SUITS, canonical_digest
from .paired import DecisionKey, paired_report

WEIGHT_DEFINITION = "joint_exact_bet_exposure_probability/v1"


def _card_index(card):
    return CARD_RANKS.index(card[0]) + 13 * CARD_SUITS.index(card[1])


def _project(snapshot, seat_ids):
    all_weights, by_occurrence = defaultdict(list), {}
    seen = set()
    for decision in snapshot.decisions:
        if decision.actor not in seat_ids or any(a.seat not in seat_ids for a in decision.history):
            raise ValueError("unmapped seat")
        key = DecisionKey(
            tuple((seat_ids[a.seat], a.id) for a in decision.history),
            seat_ids[decision.actor],
            tuple(map(_card_index, (*snapshot.flop, decision.turn, decision.river))),
            tuple(a.id for a in decision.actions),
        )
        history = canonical_digest([asdict(a) for a in decision.history])
        for combo in decision.combos:
            holding = (key, tuple(sorted(combo.cards)))
            if holding in seen:
                raise ValueError("duplicate projected holding")
            seen.add(holding)
            if combo.weight is None:
                raise ValueError("unknown projected weight")
            occurrence = (decision.turn, decision.river, decision.actor, history,
                          decision.infoset, combo.id)
            identity = canonical_digest({"cards": sorted(combo.cards),
                                         "history": [asdict(a) for a in decision.history],
                                         "actions": [asdict(a) for a in decision.actions]})
            by_occurrence[occurrence] = (key, combo.weight, identity)
            all_weights[key].append(combo.weight)
    return all_weights, by_occurrence


def _selected(resolution):
    return {(r["turn"], r["river"], r["actor"], canonical_digest(r["history"]),
             r["infoset"], r["combo"]) for r in resolution["rows"]}


def reconcile_paired(baseline, scenario, selection_keys, baseline_snapshot,
                     scenario_snapshot, selection, seat_ids, *, complete_keys=(),
                     receipt=None, texture_id=None):
    """Compare explicitly complete projections against each study's own reach.

    Selection is bound to the baseline. The scenario snapshot must identify
    that baseline and preserve selected occurrences. Each snapshot supplies
    joint exact-bet exposure weights, including chance and action reach.
    """
    if (baseline.tree != baseline_snapshot.tree_digest
            or scenario.tree != scenario_snapshot.tree_digest
            or baseline.tree != scenario.tree
            or baseline.generation != baseline_snapshot.strategy_digest
            or scenario.generation != scenario_snapshot.strategy_digest
            or scenario_snapshot.baseline_digest != baseline.generation
            or baseline.game != baseline_snapshot.game
            or scenario.game != scenario_snapshot.game or baseline.game != scenario.game
            or baseline_snapshot.flop != scenario_snapshot.flop):
        raise ValueError("study and selector identities differ")
    if any(s.weight_definition != WEIGHT_DEFINITION
           for s in (baseline_snapshot, scenario_snapshot)):
        raise ValueError("joint exact-bet exposure weights required")
    if set(seat_ids.values()) != {0, 1} or len(seat_ids) != 2:
        raise ValueError("explicit two-seat mapping required")
    report = paired_report(baseline, scenario, selection_keys)
    resolution = resolve(baseline_snapshot, selection, texture_id)
    manifest = audit_manifest(resolution, receipt)
    if resolution["abstention_reasons"]:
        raise ValueError("selector abstained")
    scenario_selection = replace(selection, strategy_digest=scenario_snapshot.strategy_digest,
                                 generation=scenario_snapshot.generation,
                                 baseline_digest=scenario_snapshot.baseline_digest)
    scenario_resolution = resolve(scenario_snapshot, scenario_selection, texture_id)
    selected = _selected(resolution)
    if selected != _selected(scenario_resolution):
        raise ValueError("selected occurrences differ between studies")

    complete = set(complete_keys)
    selected_keys = set(selection_keys)
    if not complete <= selected_keys:
        raise ValueError("complete keys must belong to the paired selection")
    checks = {key: {"key": key} for key in selected_keys}
    totals = {}
    baseline_occurrences = None
    for label, study, snapshot in (("baseline", baseline, baseline_snapshot),
                                    ("scenario", scenario, scenario_snapshot)):
        weights, occurrences = _project(snapshot, seat_ids)
        if not selected <= occurrences.keys():
            raise ValueError("selected occurrence missing from projection")
        identities = {occurrence: occurrences[occurrence][2] for occurrence in selected}
        if baseline_occurrences is None:
            baseline_occurrences = identities
        elif identities != baseline_occurrences:
            raise ValueError("selected holding or action identities differ")
        chosen = defaultdict(list)
        for occurrence in selected:
            key, weight, _ = occurrences[occurrence]
            chosen[key].append(weight)
        proposed_mass = fsum(w for group in chosen.values() for w in group)
        expected = resolution if label == "baseline" else scenario_resolution
        if expected["mass"]["selected"] is None or abs(
                proposed_mass - expected["mass"]["selected"]) > 1e-10:
            raise ValueError("selector mass does not match reconstructed projection")
        totals[label] = {
            "proposed_projection_mass": proposed_mass,
            "proposed_mass_outside_report_selection": fsum(
                w for key, group in chosen.items() if key not in selected_keys for w in group),
        }
        rows = {row.key: row for row in study.rows}
        for key in selected_keys:
            row = rows.get(key)
            total, proposed = fsum(weights.get(key, ())), fsum(chosen.get(key, ()))
            status = "incomplete_projection"
            if key in complete:
                if key not in weights or row is None:
                    raise ValueError("complete projection lacks paired evidence")
                if abs(total - row.exposure) > 1e-10:
                    raise ValueError("selector and paired exposure differ")
                status = "matched"
            checks[key][label] = {"status": status, "projected_exposure": total,
                                  "proposed_lock_exposure": proposed,
                                  "paired_exposure": row.exposure if row else None}
    return {"schema": "pe-paired-lock-reconciliation/v1", "paired": report,
            "selector_manifest": manifest, "decisions": [checks[k] for k in sorted(checks)],
            "projection_totals": totals, "live_enforcement_verified": False}
