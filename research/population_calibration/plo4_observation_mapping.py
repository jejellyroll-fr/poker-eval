"""Offline, context-preserving mapping of synthetic PLO4 river observations.

The v1 calibration format lacks ordered boards and exposure metadata. Each
eligible observation is therefore validated as a separate v1 dataset with
its complete context retained in this versioned mapping report.
"""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

from .validate_observations import ObservationError, context_hash, iso_utc, validate_dataset

SCHEMA = "pe-plo4-observation-producer/v1"
REPORT = "pe-plo4-observation-mapping/v1"
FOLDER = Path(__file__).parent / "fixtures"
DEFAULT_PRODUCER = FOLDER / "plo4-observation-producer-v1.json"
DEFAULT_TARGETS = FOLDER / "plo4-observation-targets-v1.json"
SYNTHETIC_PRODUCER_DIGEST = "sha256:4a710639343d18f1b2226dc8bcaac25cde3005b42bd01a0a8153b7a8b61a8ed3"
CONTEXT_FIELDS = {"variant", "table_size", "seats_in_hand", "actor_position",
                  "stakes_bb", "stack_bb", "rake_pct", "rake_cap_bb",
                  "pot_bb", "size_convention", "flop", "turn", "river",
                  "texture", "history", "legal_actions"}
HISTORY = [
    {"street": street, "seat": seat, "position": position, "action": action, "size_bb": size}
    for street, seat, position, action, size in (
        ("flop", 0, "BB", "check", None), ("flop", 1, "BTN", "check", None),
        ("turn", 0, "BB", "check", None), ("turn", 1, "BTN", "check", None),
        ("river", 0, "BB", "check", None), ("river", 1, "BTN", "bet_pot", 10))]


def digest(value):
    return "sha256:" + sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                        allow_nan=False).encode()).hexdigest()


def producer_digest(manifest):
    return digest({k: v for k, v in manifest.items() if k != "sha256"})


def _eligibility(row, targets):
    context = row.get("context")
    if not isinstance(context, dict) or set(context) != CONTEXT_FIELDS:
        return "missing_or_unknown_context_fields", None
    if (context["variant"] != "plo4" or context["seats_in_hand"] != 2 or
            context["table_size"] != 2 or context["actor_position"] != "BB" or
            context["history"] != HISTORY):
        return "unsupported_game_or_line", None
    if any(type(context[k]) not in (int, float) for k in
           ("stakes_bb", "stack_bb", "rake_pct", "rake_cap_bb", "pot_bb")):
        return "missing_economics", None
    if (context["stakes_bb"] <= 0 or context["stack_bb"] <= 0 or context["pot_bb"] <= 0 or
            not 0 <= context["rake_pct"] <= 100 or context["rake_cap_bb"] < 0 or
            context["size_convention"] != "chips_added_bb"):
        return "unsupported_economics_or_units", None
    if not isinstance(context["flop"], list):
        return "invalid_ordered_board", None
    cards = [*context["flop"], context["turn"], context["river"]]
    if (len(context["flop"]) != 3 or
            any(not isinstance(c, str) or len(c) != 2 or c[0] not in "23456789TJQKA"
                or c[1] not in "cdhs" for c in cards) or len(set(cards)) != 5):
        return "invalid_ordered_board", None
    if not any(t["context"] == context for t in targets["decisions"]):
        return "no_exact_context_match", None
    actions = context["legal_actions"]
    if (not isinstance(actions, list) or not all(isinstance(a, dict) for a in actions) or
            [a.get("kind") for a in actions] != ["fold", "call", "raise"] or
            [a.get("id") for a in actions] != ["fold", "call", "raise_pot"] or
            [a.get("size_bb") for a in actions[:2]] != [None, None] or
            not isinstance(actions[-1].get("size_bb"), (int, float)) or
            actions[-1]["size_bb"] != 4 * context["pot_bb"] or context["pot_bb"] != 10):
        return "unsupported_action_vocabulary", None
    if not isinstance(row.get("counts"), dict) or set(row["counts"]) != {a["id"] for a in actions}:
        return "missing_action_counts", None
    counts = row["counts"]
    total, facing, decisions = (row.get(k) for k in
                                ("response_count", "facing_bet_count", "decision_count"))
    if any(type(n) is not int or n < 0 for n in (total, facing, decisions, *counts.values())):
        return "invalid_counts", None
    if not facing or total != facing or sum(counts.values()) != total or facing > decisions:
        return "incomplete_or_incompatible_denominator", None
    uncertainty = row.get("uncertainty")
    if not isinstance(uncertainty, dict) or uncertainty.get("method") != "cluster-bootstrap/v1":
        return "missing_source_uncertainty", None
    interval = uncertainty.get("fold_interval")
    if (not isinstance(interval, list) or len(interval) != 2 or
            any(type(x) not in (int, float) for x in interval) or
            not 0 <= interval[0] <= interval[1] <= 1 or
            type(uncertainty.get("clusters")) is not int or uncertainty["clusters"] <= 0):
        return "invalid_source_uncertainty", None
    return None, next(t["id"] for t in targets["decisions"] if t["context"] == context)


def map_observations(manifest, targets, expected_digest):
    if manifest.get("schema") != SCHEMA or producer_digest(manifest) != expected_digest or \
            manifest.get("sha256") != expected_digest:
        raise ValueError("producer schema or digest mismatch")
    if targets.get("schema") != "pe-plo4-observation-targets/v1":
        raise ValueError("unsupported target schema")
    if manifest.get("source", {}).get("kind") != "synthetic" or not manifest["source"].get("id"):
        raise ValueError("this adapter supports declared synthetic sources only")
    if len({r["id"] for r in manifest["rows"]}) != len(manifest["rows"]):
        raise ValueError("duplicate producer row ID")
    ids = [t["id"] for t in targets["decisions"]]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate target identity")
    prepared, windows, overlapping = [], {}, set()
    for row in manifest["rows"]:
        reason, target = _eligibility(row, targets)
        if not reason:
            window = row.get("window", {})
            try:
                start = iso_utc(window.get("start_utc"), "start_utc")
                end = iso_utc(window.get("end_utc"), "end_utc")
            except (ObservationError, AttributeError):
                reason = "invalid_window"
            if not reason and start >= end:
                reason = "invalid_window"
            if not reason:
                key = (manifest["source"]["id"], target)  # target matching uses numeric equality
                for old_id, old_start, old_end in windows.get(key, []):
                    if start < old_end and old_start < end:
                        overlapping.update((old_id, row["id"]))
                windows.setdefault(key, []).append((row["id"], start, end))
        prepared.append((row, reason, target))
    results = []
    for row, reason, target in prepared:
        if row["id"] in overlapping:
            reason = "overlapping_window"
        record = {"row_id": row["id"], "target_id": target, "context": deepcopy(row.get("context")),
                  "window": deepcopy(row.get("window")), "source_uncertainty": deepcopy(row.get("uncertainty")),
                  "counts": deepcopy(row.get("counts")), "decision_count": row.get("decision_count"),
                  "facing_bet_count": row.get("facing_bet_count"),
                  "response_count": row.get("response_count"), "eligible": not reason,
                  "reason": reason, "calibration_v1": None}
        if not reason:
            c = row["context"]
            context = {k: c[k] for k in ("variant", "stakes_bb", "rake_pct", "rake_cap_bb",
                                          "table_size", "actor_position")}
            context["ordered_history"] = [{k: h[k] for k in ("seat", "position", "action", "size_bb")}
                                          for h in c["history"]]
            observation = {"context": context, "context_sha256": context_hash(context),
                           "opportunity_definition": "Exact river pot bet faced after declared checked streets",
                           "opportunities": row["facing_bet_count"], "legal_actions": c["legal_actions"],
                           "observed_counts": row["counts"]}
            dataset = {"schema": "pe-population-observations/v1", "dataset_id": row["id"],
                       "source": {"kind": "synthetic", "reference": manifest["source"]["id"],
                                  "artifact_sha256": expected_digest},
                       "sampling_window": row["window"],
                       "selection": {"private_cards_observed": False, "showdown_only": False,
                                     "censoring": "Synthetic complete response counts",
                                     "selection_bias_corrected": False},
                       "uncertainty": {"method": "wilson-marginal-dirichlet-symmetric-v1",
                                       "confidence_level": .95, "prior_per_action": .5},
                       "observations": [observation]}
            validate_dataset(dataset)
            record["calibration_v1"] = dataset
            record["conditional_fold_frequency"] = row["counts"]["fold"] / row["facing_bet_count"]
        results.append(record)
    return {"schema": REPORT, "source": deepcopy(manifest["source"]),
            "producer_sha256": expected_digest, "targets_sha256": digest(targets),
            "automatic_policy_export": False, "rows": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--producer", type=Path, default=DEFAULT_PRODUCER)
    parser.add_argument("--targets", type=Path, default=DEFAULT_TARGETS)
    parser.add_argument("--expected-digest", default=SYNTHETIC_PRODUCER_DIGEST,
                        help="pinned producer digest, defaults to the synthetic fixture")
    args = parser.parse_args()
    result = map_observations(json.loads(args.producer.read_text()), json.loads(args.targets.read_text()),
                              args.expected_digest)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
