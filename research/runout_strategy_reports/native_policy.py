"""Project a bound pe-strategy-policy-rows/v1 export into one decision."""
import hashlib
import json
from math import fsum, isfinite
from pathlib import Path
import re

from .report import Decision, _valid


def load_policy_decision(path, identity, context_hash, action_ids, total_weight, policy="source", *,
                         hand_card_count=4, export_sha256=None, dead_cards=()):
    """Use an explicit board/action binding and denominator for native row weights.

    Native row weights alone do not establish the probability of reaching a
    public decision. total_weight is the caller's board-conditional mass for
    all possible hands before this decision, in the same weight units.
    """
    if (policy not in ("source", "candidate") or type(total_weight) not in (int, float)
            or not isfinite(total_weight) or total_weight <= 0
            or type(hand_card_count) is not int or hand_card_count not in (2, 4, 5, 6)):
        raise ValueError("invalid policy or reach denominator")
    if tuple(action_ids) != identity.actions:
        raise ValueError("native action order differs from decision identity")
    dead_cards = tuple(dead_cards)
    if (any(type(card) is not int or not 0 <= card < 52 for card in dead_cards) or
            len(set(dead_cards)) != len(dead_cards)):
        raise ValueError("invalid dead cards")
    blocked_mask = sum(1 << card for card in set(identity.board) | set(dead_cards))
    data = Path(path).read_bytes()
    actual_sha256 = hashlib.sha256(data).hexdigest()
    if export_sha256 is not None and (not isinstance(export_sha256, str) or
            not re.fullmatch(r"[0-9a-f]{64}", export_sha256) or export_sha256 != actual_sha256):
        raise ValueError("native policy export digest differs from binding")
    records = [json.loads(line) for line in data.splitlines() if line.strip()]
    if not records:
        raise ValueError("empty native policy export")
    header, *rows = records
    hashes = ("decision_context_hash", "source_policy_sha256", "source_rows_sha256")
    if (header.get("schema") != "pe-strategy-policy-rows/v1" or
            any(not re.fullmatch(r"sha256:[0-9a-f]{64}", str(header.get(k, ""))) for k in hashes) or
            header["decision_context_hash"] != context_hash or header.get("fallback") != "source_policy" or
            header.get("row_count") != len(rows) or header.get("action_count") != len(action_ids) or
            type(header.get("hand_card_count")) is not int or
            header["hand_card_count"] != hand_card_count):
        raise ValueError("native policy manifest does not match binding")
    seen, hands, weighted, evs = set(), set(), [], []
    for row in rows:
        if (row.get("schema") != "pe-strategy-policy-row/v1" or
                any(row.get(k) != header[k] for k in hashes) or
                type(row.get("ordinal")) is not int or row["ordinal"] in seen or
                not isinstance(row.get("hand_id"), str) or
                not re.fullmatch(r"0x[0-9a-fA-F]{1,16}", row["hand_id"])):
            raise ValueError("native policy row identity mismatch")
        seen.add(row["ordinal"])
        hand = int(row["hand_id"], 16)
        if (hand in hands or hand >= 1 << 52 or hand.bit_count() != hand_card_count or
                hand & blocked_mask):
            raise ValueError("invalid or blocked private hand")
        hands.add(hand)
        weight = row["reach_weight"]
        probs = row[policy + "_action_probabilities"]
        ev = row.get("conditional_action_ev")
        if (type(weight) not in (int, float) or not isfinite(weight) or weight < 0 or
                len(probs) != len(action_ids) or
                any(type(p) not in (int, float) or not isfinite(p) or p < 0 for p in probs) or
                abs(fsum(probs) - 1) > 1e-9 or (ev is not None and (len(ev) != len(action_ids) or
                any(type(x) not in (int, float) or not isfinite(x) for x in ev)))):
            raise ValueError("invalid native policy evidence")
        weighted.append((weight, probs))
        if weight > 0:
            evs.append((weight, ev))
    if seen != set(range(len(rows))):
        raise ValueError("native row ordinals must be complete")
    mass = fsum(w for w, _ in weighted)
    if mass > total_weight * (1 + 1e-9):
        raise ValueError("reach exceeds declared denominator")
    probs = tuple(fsum(w * p[i] for w, p in weighted) / mass for i in range(len(action_ids))) if mass else None
    ev = (tuple(fsum(w * v[i] for w, v in evs) / mass for i in range(len(action_ids)))
          if mass and all(v is not None for _, v in evs) else None)
    decision = Decision(identity, probs, min(1., mass / total_weight), ev)
    if _valid(decision) not in (None, "missing_policy"):
        raise ValueError("invalid bound decision identity")
    return decision, {"schema": "pe-native-policy-binding/v1", "export_sha256": actual_sha256,
                      "export_pinned": export_sha256 is not None,
                      "context_hash": context_hash, "policy": policy, "hand_card_count": hand_card_count,
                      "dead_cards": list(dead_cards),
                      "weight_denominator": total_weight,
                      "weight_definition": "native reach weight / declared board-conditional total"}
